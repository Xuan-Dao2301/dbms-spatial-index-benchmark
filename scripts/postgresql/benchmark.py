#!/usr/bin/env python3
"""PostgreSQL/PostGIS GiST benchmark — standalone edition.

Consolidated from the final-v1 benchmark and its two helper modules.
Run from the repository root: python scripts/postgresql/benchmark.py
Set PGPASSWORD to your local database password before running.
Historical benchmark results were produced by the original modular edition.
"""
import argparse
import csv
import itertools
import math
import time

# BEGIN EMBEDDED SHARED SOURCE
"""Shared benchmark settings and reproducible output helpers."""
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SIZES = (100000, 1000000)
SCENARIOS = ('without_index', 'with_index')
QUERIES = ('Q1', 'Q2', 'Q3')
WARMUP, MEASURED = 5, 20
LON, LAT = 105.84, 21.03
EARTH_RADIUS, RADIUS = 6378100.0, 2000.0
VERSION = 'final-v1'


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def sha256(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def statistics_ms(samples):
    q1, _, q3 = statistics.quantiles(samples, n=4, method='inclusive')
    p95 = statistics.quantiles(samples, n=100, method='inclusive')[94]
    return {k: round(v, 6) for k, v in {
        'median_ms': statistics.median(samples), 'min_ms': min(samples),
        'max_ms': max(samples), 'iqr_ms': q3-q1, 'p95_ms': p95,
        'mean_ms': statistics.mean(samples),
    }.items()}


def scenario_order(reverse):
    return tuple(reversed(SCENARIOS)) if reverse else SCENARIOS


def docker_value(args):
    try:
        p = subprocess.run(['docker', *args], capture_output=True, text=True,
                           timeout=12, check=True)
        return json.loads(p.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return {'unavailable': type(e).__name__}


def environment(container):
    # Only collect selected fields; never dump environment variables or credentials.
    docker = docker_value(['info', '--format', '{{json .}}'])
    docker = {k: docker.get(k) for k in ('NCPU','MemTotal','OperatingSystem','ServerVersion','OSType','Architecture')} if 'NCPU' in docker else docker
    inspect = {}
    for key, expr in [('image_id','.Image'),('memory_limit_bytes','.HostConfig.Memory'),
                      ('nano_cpus','.HostConfig.NanoCpus'),('cpu_set','.HostConfig.CpusetCpus'),
                      ('mount_types','.Mounts'),('running','.State.Running')]:
        value = docker_value(['inspect','--format','{{json '+expr+'}}',container])
        if key == 'mount_types' and isinstance(value,list):
            value = [{'type': m.get('Type'), 'destination': m.get('Destination')} for m in value]
        inspect[key] = value
    return {'host_environment':platform.platform(), 'processor':platform.processor(),
            'logical_cpus':os.cpu_count(), 'python':platform.python_version(),
            'docker':docker,'container':inspect}


def common_metadata(order, script, container):
    return {**environment(container), 'benchmark_version': VERSION,
            'started_at_utc': utc_now(), 'script_sha256':sha256(script),
            'shared_sha256':sha256(__file__), 'reference_longitude':LON,
            'reference_latitude':LAT, 'mongodb_earth_radius':EARTH_RADIUS,
            'target_radius_m':RADIUS, 'warmup_runs':WARMUP,
            'measured_runs':MEASURED,'scenario_order':list(order),
            'dataset_sizes':list(SIZES), 'query_order':list(QUERIES),
            'timing_scope':'perf_counter: execute/aggregate through full result fetch; verification excluded',
            'statistics_method':'median; inclusive linear interpolation for quartiles and P95; milliseconds',
            'cache_condition':'warm-up before every workload; no deliberate cold-cache reset'}
# END EMBEDDED SHARED SOURCE

import psycopg2

# ==================== CONFIGURATION ====================

PROJECT_DIR = Path(__file__).resolve().parents[2]
DATASET_DIR = PROJECT_DIR / "datasets"
OUTPUT_DIR = (
    PROJECT_DIR / "results" / "postgresql_final"
    / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
)

MONGO_EARTH_RADIUS = EARTH_RADIUS
TARGET_RADIUS = RADIUS
REFERENCE_LON, REFERENCE_LAT = LON, LAT
WARMUP_RUNS, MEASURED_RUNS = WARMUP, MEASURED
RADIUS_METERS = None  # Measured and configured before benchmarking.


def embedded_shared_sha256():
    """Hash the actual embedded shared source, with original LF line endings."""
    source = Path(__file__).read_bytes().replace(b"\r\n", b"\n")
    block = source.split(b"# BEGIN EMBEDDED SHARED SOURCE\n", 1)[1]
    block = block.split(b"# END EMBEDDED SHARED SOURCE\n", 1)[0]
    return hashlib.sha256(block).hexdigest()


DB_CONFIG = {
    "host": os.getenv("PGHOST", "localhost"),
    "port": int(os.getenv("PGPORT", "5432")),
    "dbname": os.getenv("PGDATABASE", "driver_db"),
    "user": os.getenv("PGUSER", "postgres"),
    "password": os.getenv("PGPASSWORD", "postgres"),
}

TABLES = {
    100000: "drivers_100k",
    1000000: "drivers_1m",
}

INDEXES = {
    "drivers_100k": "idx_drivers_100k_location",
    "drivers_1m": "idx_drivers_1m_location",
}

QUERY_TEMPLATES = {
    "Q1": """
        SELECT id
        FROM {table}
        ORDER BY location <->
            ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography
        LIMIT 10
    """,
    "Q2": """
    SELECT COUNT(*)
    FROM {table}
    WHERE ST_DWithin(
        location,
        ST_SetSRID(
            ST_MakePoint(%s, %s), 4326
        )::geography,
        %s,
        false
    )
""",
    "Q3": """
        SELECT id
        FROM {table}
        WHERE status = 'available'
          AND ST_DWithin(
              location,
              ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
              %s,
              false
          )
        ORDER BY location <->
            ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography
        LIMIT 10
    """,
}


# ==================== DATABASE HELPERS ====================

def query_params(query_name):
    if query_name == "Q1":
        return (REFERENCE_LON, REFERENCE_LAT)
    if query_name == "Q2":
        return (REFERENCE_LON, REFERENCE_LAT, RADIUS_METERS)
    return (
        REFERENCE_LON, REFERENCE_LAT, RADIUS_METERS,
        REFERENCE_LON, REFERENCE_LAT,
    )


def write_csv(path, rows, fieldnames):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def set_index_state(conn, enabled):
    """Drop benchmark GiST indexes for baseline, or create them for indexed run."""
    with conn.cursor() as cur:
        if not enabled:
            for index_name in INDEXES.values():
                cur.execute(f'DROP INDEX IF EXISTS "{index_name}";')
        else:
            for table, index_name in INDEXES.items():
                cur.execute(
                    f'CREATE INDEX IF NOT EXISTS "{index_name}" '
                    f'ON {table} USING GIST (location);'
                )

        for table in TABLES.values():
            cur.execute(f"ANALYZE {table};")


def walk_plan(node, scan_nodes):
    node_type = node.get("Node Type", "")
    if "Scan" in node_type:
        scan_nodes.append(node)
    for child in node.get("Plans", []):
        walk_plan(child, scan_nodes)


def explain_query(conn, sql, params):
    explain_sql = "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql
    with conn.cursor() as cur:
        cur.execute(explain_sql, params)
        raw = cur.fetchone()[0]

    # psycopg2 may return JSON as an already-decoded Python object or as text.
    document = json.loads(raw) if isinstance(raw, str) else raw
    root = document[0]
    plan = root["Plan"]

    scan_nodes = []
    walk_plan(plan, scan_nodes)

    scan_types = sorted({n.get("Node Type", "") for n in scan_nodes})
    index_names = sorted({
        n["Index Name"] for n in scan_nodes if n.get("Index Name")
    })

    return {
        "execution_time_ms": round(root.get("Execution Time", 0), 3),
        "scan_type": "; ".join(scan_types) if scan_types else plan.get("Node Type", ""),
        "index_name": "; ".join(index_names),
        "actual_rows": plan.get("Actual Rows", ""),
        "shared_hit_blocks": plan.get("Shared Hit Blocks", 0),
        "shared_read_blocks": plan.get("Shared Read Blocks", 0),
        "plan_json": json.dumps(document, ensure_ascii=False),
    }


# ==================== IMPORT DATA ====================

def prepare_data(conn):
    for size, table in TABLES.items():
        csv_path = DATASET_DIR / f"drivers_{size}.csv"

        if not csv_path.exists():
            raise FileNotFoundError(csv_path)

        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT to_regclass(%s);",
                    (f"public.{table}",)
                )

                exists = cur.fetchone()[0]

                if exists is None:
                    print(f"Importing {csv_path.name}...")

                    cur.execute(f"""
                        CREATE TABLE {table} (
                            id BIGINT PRIMARY KEY,
                            status VARCHAR(20) NOT NULL,
                            longitude DOUBLE PRECISION NOT NULL,
                            latitude DOUBLE PRECISION NOT NULL,
                            location GEOGRAPHY(Point, 4326)
                        );
                    """)

                    cur.execute("""
                        CREATE TEMP TABLE raw_drivers (
                            id BIGINT,
                            status VARCHAR(20),
                            longitude DOUBLE PRECISION,
                            latitude DOUBLE PRECISION
                        ) ON COMMIT DROP;
                    """)

                    with csv_path.open(
                        "r", encoding="utf-8-sig", newline=""
                    ) as f:
                        cur.copy_expert("""
                            COPY raw_drivers
                            FROM STDIN
                            WITH (FORMAT CSV, HEADER TRUE)
                        """, f)

                    cur.execute(f"""
                        INSERT INTO {table} (
                            id, status, longitude,
                            latitude, location
                        )
                        SELECT
                            id,
                            status,
                            longitude,
                            latitude,
                            ST_SetSRID(
                                ST_MakePoint(
                                    longitude, latitude
                                ), 4326
                            )::geography
                        FROM raw_drivers;
                    """)

                cur.execute(f"""
                    SELECT COUNT(*), COUNT(location)
                    FROM {table};
                """)

                total, locations = cur.fetchone()

                if total != size or locations != size:
                    raise RuntimeError(
                        f"Invalid data in {table}: "
                        f"{total} rows, {locations} locations"
                    )

                cur.execute(f"ANALYZE {table};")

                print(
                    f"{table}: {total:,} rows, "
                    f"{locations:,} valid locations"
                )


# ==================== RADIUS ====================

def configure_radius(conn):
    global RADIUS_METERS
    with conn.cursor() as cur:
        cur.execute("""
            SELECT ST_Distance(
                'SRID=4326;POINT(0 0)'::geography,
                'SRID=4326;POINT(1 0)'::geography,
                false
            );
        """)

        distance = cur.fetchone()[0]

    pg_radius = distance / math.radians(1)

    RADIUS_METERS = (
        TARGET_RADIUS
        * pg_radius
        / MONGO_EARTH_RADIUS
    )

    print(f"PostGIS Earth radius: {pg_radius:.6f} m")
    print(f"MongoDB Earth radius: {MONGO_EARTH_RADIUS} m")
    print(f"Target radius: {TARGET_RADIUS} m")
    print(f"PostGIS query radius: {RADIUS_METERS:.6f} m")

    return pg_radius


# ==================== INDEX VALIDATION ====================

def validate_data(conn):
    manifest = {}
    for size, table in TABLES.items():
        source = DATASET_DIR / f"drivers_{size}.csv"
        print(f"Checking {table} against {source.name}...", flush=True)
        with conn:
            with conn.cursor(name=f"validate_{size}") as cur:
                cur.itersize = 5000
                cur.execute(f"""SELECT id, status, longitude, latitude,
                    ST_X(location::geometry), ST_Y(location::geometry),
                    ST_SRID(location::geometry), ST_IsEmpty(location::geometry)
                    FROM public.{table} ORDER BY id""")
                n = 0
                with source.open('r', encoding='utf-8-sig', newline='') as f:
                    for row, dbrow in itertools.zip_longest(csv.DictReader(f), cur):
                        n += 1
                        if row is None or dbrow is None:
                            raise RuntimeError(f"{table}: row count mismatch at {n}")
                        lon, lat = float(row['longitude']), float(row['latitude'])
                        expected = (int(row['id']), row['status'], lon, lat, lon, lat, 4326, False)
                        if tuple(dbrow) != expected:
                            raise RuntimeError(f"{table}: CSV or geography mismatch at row {n}")
                if n != size:
                    raise RuntimeError(f"{table}: expected {size}, got {n}")
        manifest[str(size)] = {'count': n, 'source': source.name,
                               'csv_sha256': sha256(source)}
    return manifest


def check_indexes(conn, indexed=None):
    manifest = {}
    with conn.cursor() as cur:
        for table in TABLES.values():
            cur.execute("""SELECT ci.relname, am.amname, i.indisprimary,
                         i.indisvalid, i.indisready, i.indisunique,
                         i.indnkeyatts, i.indnatts, i.indpred IS NULL,
                         i.indexprs IS NULL, a.attname, op.opcname,
                         pg_get_indexdef(i.indexrelid)
                FROM pg_index i JOIN pg_class ct ON ct.oid=i.indrelid
                JOIN pg_namespace ns ON ns.oid=ct.relnamespace
                JOIN pg_class ci ON ci.oid=i.indexrelid
                JOIN pg_am am ON am.oid=ci.relam
                LEFT JOIN pg_attribute a ON a.attrelid=ct.oid AND a.attnum=i.indkey[0]
                LEFT JOIN pg_opclass op ON op.oid=i.indclass[0]
                WHERE ns.nspname='public' AND ct.relname=%s
                ORDER BY ci.relname""", (table,))
            rows = cur.fetchall()
            pkey = f"{table}_pkey"
            gist = INDEXES[table]
            names = {r[0] for r in rows}
            if pkey not in names or names - {pkey, gist}:
                raise RuntimeError(f"{table}: unexpected index set {names}")
            if indexed is not None and (gist in names) != indexed:
                raise RuntimeError(f"{table}: index state mismatch")
            for r in rows:
                name, method, primary, valid, ready, unique, nkey, natts, full, simple, column, opclass, definition = r
                common = valid and ready and nkey == natts == 1 and full and simple
                correct = (method == 'btree' and primary and unique and column == 'id') if name == pkey else (method == 'gist' and not primary and not unique and column == 'location' and opclass == 'gist_geography_ops')
                if not (common and correct):
                    raise RuntimeError(f"{table}: unexpected definition: {definition}")
            manifest[table] = [r[-1] for r in rows]
    return manifest


def pg_settings(conn):
    names = ['shared_buffers','work_mem','effective_cache_size','random_page_cost',
             'seq_page_cost','max_parallel_workers_per_gather','max_parallel_workers',
             'max_worker_processes','parallel_leader_participation','jit',
             'enable_seqscan','enable_indexscan','enable_indexonlyscan','enable_bitmapscan',
             'default_statistics_target','autovacuum','track_io_timing',
             'max_parallel_maintenance_workers','maintenance_work_mem','search_path']
    with conn.cursor() as cur:
        cur.execute("SELECT name, setting, unit, source FROM pg_settings WHERE name = ANY(%s) ORDER BY name", (names,))
        return {name: {'setting':value,'unit':unit,'source':source} for name,value,unit,source in cur.fetchall()}


# ==================== BENCHMARK QUERY ====================

def timed_query(conn, name, sql, params):
    with conn.cursor() as cur:
        start = time.perf_counter()
        cur.execute(sql, params)
        rows = cur.fetchall()
        elapsed_ms = (time.perf_counter() - start) * 1000
    if name == 'Q2':
        if len(rows) != 1:
            raise RuntimeError('COUNT(*) must return one row')
        return elapsed_ms, int(rows[0][0])
    return elapsed_ms, [r[0] for r in rows]


def run_scenario(conn, scenario):
    indexed = scenario == 'with_index'
    set_index_state(conn, indexed)
    save_json(f'indexes_{scenario}.json', check_indexes(conn, indexed))
    verification = verify_results(conn)
    summary, timings = [], []
    for size, table in TABLES.items():
        explain_rows = []
        for name, template in QUERY_TEMPLATES.items():
            sql = template.format(table=table)
            params = query_params(name)
            expected = verification[str(size)][name]
            if name != 'Q2' and (expected['count'] > 10 or (name == 'Q1' and expected['count'] != 10)):
                raise RuntimeError(f'{table} {name}: invalid result count')
            target = expected['count'] if name == 'Q2' else expected['ids']
            print(f'{scenario} {size} {name}: {WARMUP} warm-up + {MEASURED} measured', flush=True)
            for _ in range(WARMUP):
                _, value = timed_query(conn, name, sql, params)
                if value != target:
                    raise RuntimeError(f'{table} {name}: warm-up result mismatch')
            samples = []
            for run in range(1, MEASURED+1):
                elapsed, value = timed_query(conn, name, sql, params)
                if value != target:
                    raise RuntimeError(f'{table} {name}: result mismatch at run {run}')
                samples.append(elapsed)
                timings.append({'dataset_size':size,'query':name,'run':run,
                                'elapsed_ms':round(elapsed,9)})
            summary.append({'database':'PostgreSQL','dataset_size':size,'query':name,
                            'warmup_runs':WARMUP,'measured_runs':MEASURED,
                            **statistics_ms(samples),'final_results':expected['count']})
            plan = explain_query(conn, sql, params)
            doc = json.loads(plan['plan_json'])
            nodes = []
            def visit(node):
                nodes.append(node)
                for child in node.get('Plans',[]):
                    visit(child)
            visit(doc[0]['Plan'])
            if indexed and INDEXES[table] not in plan['index_name']:
                print(f'NOTE: {table} {name}: GiST exists but planner did not use it', flush=True)
            if not indexed and INDEXES[table] in plan['index_name']:
                raise RuntimeError('GiST unexpectedly used in baseline')
            explain_rows.append({'query':name,'dataset_size':size,**plan,
                'planning_time_ms':doc[0].get('Planning Time',''),
                'workers_planned':sum(n.get('Workers Planned',0) for n in nodes),
                'workers_launched':sum(n.get('Workers Launched',0) for n in nodes),
                'final_results':expected['count']})
            save_json(f'{scenario}/explain_{size}_{name}.json',doc)
            print(f"  median: {summary[-1]['median_ms']:.3f} ms",flush=True)
        write_csv(OUTPUT_DIR/scenario/f'explain_{"100k" if size==100000 else "1m"}.csv',explain_rows,list(explain_rows[0]))
    write_csv(OUTPUT_DIR/scenario/'summary.csv',summary,list(summary[0]))
    write_csv(OUTPUT_DIR/scenario/'timings.csv',timings,list(timings[0]))
    if verify_results(conn) != verification:
        raise RuntimeError(f'{scenario}: results changed during measurements')
    save_json(f'verification_{scenario}.json',verification)
    return verification


# ==================== VERIFICATION ====================

def verify_results(conn):
    results = {}

    with conn.cursor() as cur:
        for size, table in TABLES.items():
            dataset_results = {}

            print(f"\nVerification - {size:,} records")

            for name, template in QUERY_TEMPLATES.items():
                sql = template.format(table=table)
                params = query_params(name)

                cur.execute(sql, params)
                rows = cur.fetchall()

                if name == "Q2":
                    count = int(rows[0][0])

                    # Retrieve all matching IDs separately.
                    # This is not included in benchmark time.
                    id_sql = sql.replace(
                        "COUNT(*)", "id", 1
                    ) + " ORDER BY id"

                    cur.execute(id_sql, params)

                    ids = [
                        row[0] for row in cur.fetchall()
                    ]

                    if len(ids) != count:
                        raise RuntimeError(
                            "Q2 count mismatch"
                        )

                    dataset_results[name] = {
                        "count": count,
                        "ids": ids
                    }

                    print(f"Q2: {count:,} drivers")

                else:
                    ids = [row[0] for row in rows]

                    dataset_results[name] = {
                        "count": len(ids),
                        "ids": ids
                    }

                    print(f"{name}: {ids}")

            results[str(size)] = dataset_results

    return results


# ==================== SAVE JSON ====================

def save_json(filename, data):
    path = OUTPUT_DIR / filename

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(
            data, f,
            ensure_ascii=False,
            indent=2
        )


# ==================== MAIN ====================

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--reverse', action='store_true', help='Measure with index first')
    args = parser.parse_args()
    order = scenario_order(args.reverse)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=False)
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute('CREATE EXTENSION IF NOT EXISTS postgis;')
            cur.execute('SET search_path TO public;')
        conn.commit()
        prepare_data(conn)
        manifest = validate_data(conn)
        conn.autocommit = True
        initial_indexes = check_indexes(conn)
        pg_radius = configure_radius(conn)
        with conn.cursor() as cur:
            cur.execute('SELECT version(), PostGIS_Full_Version()')
            pg_version, postgis_version = cur.fetchone()
        metadata = {**common_metadata(order,__file__,'postgis-driver'),
                    'postgresql':pg_version,'postgis':postgis_version,
                    'psycopg2':psycopg2.__version__,
                    'source_layout':'standalone',
                    'shared_source_kind':'embedded',
                    'shared_sha256':embedded_shared_sha256(),
                    'base_script_sha256':None,
                    'postgresql_earth_radius':pg_radius,'postgresql_query_radius_m':RADIUS_METERS,
                    'datasets':manifest,'initial_indexes':initial_indexes,
                    'settings':pg_settings(conn), 'query_templates':QUERY_TEMPLATES}
        save_json('metadata.json',metadata)
        results = {s:run_scenario(conn,s) for s in order}
        checks = {str(size):{q:results['without_index'][str(size)][q]==results['with_index'][str(size)][q]
                             for q in QUERIES} for size in SIZES}
        save_json('verification_summary.json',checks)
        ok = all(v for group in checks.values() for v in group.values())
        # Restore the usual indexed state after successful completion of measurements.
        set_index_state(conn,True)
        save_json('indexes_final.json',check_indexes(conn,True))
        metadata.update({'finished_at_utc':utc_now(),'verification_passed':ok})
        save_json('metadata.json',metadata)
        print('Results saved to:', OUTPUT_DIR)
        return 0 if ok else 2
    finally:
        conn.close()


if __name__ == '__main__':
    raise SystemExit(main())
