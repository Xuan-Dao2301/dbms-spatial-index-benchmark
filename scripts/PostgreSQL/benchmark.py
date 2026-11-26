#!/usr/bin/env python3
"""
PostgreSQL/PostGIS geography + GiST benchmark.
Run from macOS; PostgreSQL is expected at localhost:5432 (Docker port mapping).
"""

import csv
import json
import os
import statistics
import time
from pathlib import Path

import psycopg2
from psycopg2.extras import RealDictCursor

# -------------------- Configuration --------------------

DB_CONFIG = {
    "host": os.getenv("PGHOST", "localhost"),
    "port": int(os.getenv("PGPORT", "5432")),
    "dbname": os.getenv("PGDATABASE", "driver_db"),
    "user": os.getenv("PGUSER", "postgres"),
    "password": os.getenv("PGPASSWORD", "postgres"),
}

WARMUP_RUNS = 5
MEASURED_RUNS = 20

# A fixed point in Hanoi: longitude first, latitude second.
REFERENCE_LON = 105.84
REFERENCE_LAT = 21.03

# Scale 2,000m from MongoDB's equatorial radius (6,378,100m)
# to PostGIS's spherical radius (6,370,986m) for exact result parity.
RADIUS_METERS = 2000 * (6370986.0 / 6378100.0)

TABLES = {
    100000: "drivers_100k",
    1000000: "drivers_1m",
}

INDEXES = {
    "drivers_100k": "idx_drivers_100k_location",
    "drivers_1m": "idx_drivers_1m_location",
}

OUTPUT_DIR = Path(__file__).resolve().parent / "results"

# Q1: 10 nearest drivers.
# Q2: all drivers within 2,000 metres.
# Q3: 10 nearest available drivers within 2,000 metres.
QUERIES = {
    "Q1": """
        SELECT id
        FROM {table}
        ORDER BY location <->
            ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography
        LIMIT 10
    """,
    "Q2": """
        SELECT id
        FROM {table}
        WHERE ST_DWithin(
            location,
            ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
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


def prepare_database(conn):
    """Ensure PostGIS and geography values exist; do not create GiST yet."""
    with conn.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS postgis;")

        for size, table in TABLES.items():
            cur.execute(
                """
                SELECT to_regclass(%s),
                       COUNT(*)::bigint,
                       COUNT(location)::bigint
                FROM """ + table
                + ";"
                , (table,)
            )
            table_exists, total_rows, populated_locations = cur.fetchone()

            if table_exists is None:
                raise RuntimeError(f"Không tìm thấy bảng {table}.")

            expected = size
            if total_rows != expected:
                raise RuntimeError(
                    f"{table} có {total_rows:,} dòng, cần {expected:,} dòng."
                )

            if populated_locations != total_rows:
                print(f"Đang tạo geography cho {table}...")
                cur.execute(
                    f"""
                    UPDATE {table}
                    SET location = ST_SetSRID(
                        ST_MakePoint(longitude, latitude), 4326
                    )::geography
                    WHERE location IS NULL;
                    """
                )

            cur.execute(
                f"SELECT COUNT(*) FROM {table} WHERE location IS NULL;"
            )
            null_count = cur.fetchone()[0]
            if null_count:
                raise RuntimeError(
                    f"{table} còn {null_count} location NULL."
                )

            cur.execute(f"ANALYZE {table};")

    print("Kiểm tra dữ liệu hoàn tất: đủ 100k và 1M, location không NULL.")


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


def run_query(conn, sql, params):
    """Return client-observed elapsed time and number of fetched result rows."""
    with conn.cursor() as cur:
        start = time.perf_counter()
        cur.execute(sql, params)
        rows = cur.fetchall()
        elapsed_ms = (time.perf_counter() - start) * 1000
    return elapsed_ms, len(rows)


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


def run_scenario(conn, scenario_name):
    enabled = scenario_name == "with_index"
    print(f"\n========== {scenario_name.upper()} ==========")
    set_index_state(conn, enabled)

    summary_rows = []
    explain_rows = {100000: [], 1000000: []}

    for size, table in TABLES.items():
        print(f"\nDataset: {size:,}")
        for query_name, template in QUERIES.items():
            sql = template.format(table=table)
            params = query_params(query_name)

            print(
                f"  {query_name}: {WARMUP_RUNS} warm-up + "
                f"{MEASURED_RUNS} measured runs",
                flush=True,
            )

            # Warm-up runs are intentionally excluded from the statistics.
            for _ in range(WARMUP_RUNS):
                run_query(conn, sql, params)

            timings = []
            result_count = None
            for _ in range(MEASURED_RUNS):
                elapsed_ms, count = run_query(conn, sql, params)
                timings.append(elapsed_ms)
                result_count = count

            summary_rows.append({
                "database": "PostgreSQL",
                "dataset_size": size,
                "query": query_name,
                "warmup_runs": WARMUP_RUNS,
                "measured_runs": MEASURED_RUNS,
                "median_ms": round(statistics.median(timings), 3),
                "min_ms": round(min(timings), 3),
                "max_ms": round(max(timings), 3),
                "final_results": result_count,
            })

            plan = explain_query(conn, sql, params)
            explain_rows[size].append({
                "query": query_name,
                "dataset_size": size,
                "execution_time_ms": plan["execution_time_ms"],
                "scan_type": plan["scan_type"],
                "index_name": plan["index_name"],
                "actual_rows": plan["actual_rows"],
                "shared_hit_blocks": plan["shared_hit_blocks"],
                "shared_read_blocks": plan["shared_read_blocks"],
                "final_results": result_count,
                "plan_json": plan["plan_json"],
            })

    scenario_dir = OUTPUT_DIR / scenario_name
    summary_fields = [
        "database", "dataset_size", "query", "warmup_runs",
        "measured_runs", "median_ms", "min_ms", "max_ms", "final_results",
    ]
    explain_fields = [
        "query", "dataset_size", "execution_time_ms", "scan_type",
        "index_name", "actual_rows", "shared_hit_blocks",
        "shared_read_blocks", "final_results", "plan_json",
    ]

    write_csv(scenario_dir / "summary.csv", summary_rows, summary_fields)
    write_csv(
        scenario_dir / "explain_100k.csv",
        explain_rows[100000],
        explain_fields,
    )
    write_csv(
        scenario_dir / "explain_1m.csv",
        explain_rows[1000000],
        explain_fields,
    )

    print(f"\nĐã ghi kết quả vào: {scenario_dir}")


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    if not DB_CONFIG["password"]:
        raise RuntimeError(
            "Chưa có mật khẩu PostgreSQL. Hãy đặt biến môi trường PGPASSWORD "
            "trước khi chạy script."
        )

    print("Đang kết nối PostgreSQL...")
    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = True

    try:
        prepare_database(conn)
        run_scenario(conn, "without_index")
        run_scenario(conn, "with_index")
    finally:
        conn.close()

    print("\nHOÀN TẤT: Đã tạo đủ 6 bảng CSV.")
    print("Lưu ý: database được giữ ở trạng thái CÓ GiST Index sau khi chạy.")


if __name__ == "__main__":
    main()
