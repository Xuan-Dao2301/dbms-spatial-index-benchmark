#!/usr/bin/env python3
"""MongoDB spatial benchmark — standalone edition.
Run from repository root: python scripts/mongodb/benchmark.py --postgres-results PATH
By default, read-only on existing benchmark collections and indexes.
Use --prepare to create missing collections from the verified source CSV files.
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

from bson import json_util
from pymongo import MongoClient, version as pymongo_version

ROOT = Path(__file__).resolve().parents[2]
TABLES = {100000: 'drivers_100k', 1000000: 'drivers_1m'}
DB_NAME = 'delivery_benchmark'


def embedded_shared_sha256():
    """Hash the original embedded shared source, normalized to LF."""
    source = Path(__file__).read_bytes().replace(b"\r\n", b"\n")
    block = source.split(b"# BEGIN EMBEDDED SHARED SOURCE\n", 1)[1]
    block = block.split(b"# END EMBEDDED SHARED SOURCE\n", 1)[0]
    return hashlib.sha256(block).hexdigest()


def collection_name(size, scenario):
    return TABLES[size] + ('_noindex' if scenario == 'without_index' else '')


def prepare_missing_collections(db, pgmeta):
    """Optional setup, outside timing: create only absent collections.

    Existing collections (even empty or incomplete ones) are never altered.
    Use a dedicated benchmark database, without other writers.
    """
    for size in SIZES:
        source = ROOT / 'datasets' / f'drivers_{size}.csv'
        if sha256(source) != pgmeta['datasets'][str(size)]['csv_sha256']:
            raise RuntimeError(f'CSV hash mismatch before setup: {source}')
    existing = set(db.list_collection_names())
    for size in SIZES:
        source = ROOT / 'datasets' / f'drivers_{size}.csv'
        for scenario in SCENARIOS:
            name = collection_name(size, scenario)
            if name in existing:
                continue
            print(f'Preparing {name} from {source.name}...', flush=True)
            col = db.create_collection(name)
            n, batch = 0, []
            try:
                with source.open('r', encoding='utf-8-sig', newline='') as f:
                    for row in csv.DictReader(f):
                        batch.append({'_id': int(row['id']), 'status': row['status'],
                                      'location': {'type': 'Point', 'coordinates': [
                                          float(row['longitude']), float(row['latitude'])]}})
                        n += 1
                        if len(batch) >= 5000:
                            col.insert_many(batch)
                            batch = []
                    if batch:
                        col.insert_many(batch)
                if n != size:
                    raise RuntimeError(f'{name}: expected {size}, imported {n}')
                if scenario == 'with_index':
                    col.create_index([('location', '2dsphere')])
            except Exception as exc:
                raise RuntimeError(f'Setup failed for {name}; partial collection retained. '
                                   'Inspect it before retrying; no existing data was deleted.') from exc
            print(f'{name}: prepared {n:,} documents', flush=True)


def pipeline(query, indexed, verify_ids=False):
    """Q2 ID enumeration is for verification only, never timed."""
    if query == 'Q2':
        # Same spherical range predicate with and without a spatial index.
        return [{'$match': {'location': {'$geoWithin': {'$centerSphere': [
            [LON, LAT], RADIUS / EARTH_RADIUS]}}}},
            {'$project': {'_id': 1}} if verify_ids else {'$count': 'total_drivers'}]
    if query not in ('Q1', 'Q3'):
        raise ValueError(f'Unknown query: {query}')
    if indexed:
        near = {'near': {'type': 'Point', 'coordinates': [LON, LAT]},
                'key': 'location', 'distanceField': 'distance_m',
                'spherical': True}
        if query == 'Q3':
            near['maxDistance'] = RADIUS
        if query == 'Q3':
            near['query'] = {'status': 'available'}
        stages = [{'$geoNear': near}]
    else:
        # Spherical law of cosines; clamp to avoid acos domain errors.
        lon = {'$degreesToRadians': {'$arrayElemAt': ['$location.coordinates', 0]}}
        lat = {'$degreesToRadians': {'$arrayElemAt': ['$location.coordinates', 1]}}
        lat0, lon0 = math.radians(LAT), math.radians(LON)
        cosine = {'$add': [
            {'$multiply': [math.sin(lat0), {'$sin': '$$lat'}]},
            {'$multiply': [math.cos(lat0), {'$cos': '$$lat'},
                           {'$cos': {'$subtract': ['$$lon', lon0]}}]}
        ]}
        distance = {'$let': {'vars': {'lat': lat, 'lon': lon},
                    'in': {'$multiply': [EARTH_RADIUS, {'$acos': {
                        '$min': [1.0, {'$max': [-1.0, cosine]}]}}]}}}
        stages = []
        if query == 'Q3':
            stages.append({'$match': {'status': 'available'}})
        stages.append({'$addFields': {'distance_m': distance}})
        if query == 'Q3':
            stages.append({'$match': {'distance_m': {'$lte': RADIUS}}})
        stages.append({'$sort': {'distance_m': 1}})
    stages.extend([{'$limit': 10}, {'$project': {'_id': 1}}])
    return stages


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json_util.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def validate_data(db):
    """Check all documents against the original CSV, outside measured runs."""
    manifest = {}
    for size in SIZES:
        source = ROOT / 'datasets' / f'drivers_{size}.csv'
        with source.open('rb') as f:
            digest = hashlib.file_digest(f, 'sha256').hexdigest()
        for scenario in SCENARIOS:
            name = collection_name(size, scenario)
            col = db[name]
            indexes = list(col.list_indexes())
            keys = [list(i['key'].items()) for i in indexes]
            expected = [[('_id', 1)]]
            if scenario == 'with_index':
                expected.append([('location', '2dsphere')])
            if sorted(map(str, keys)) != sorted(map(str, expected)) or any(i.get('hidden') or i.get('partialFilterExpression') or i.get('expireAfterSeconds') is not None for i in indexes):
                raise RuntimeError(f'{name}: unexpected indexes: {keys}')
            print(f'Checking {name} against {source.name}...', flush=True)
            n = 0
            with source.open('r', encoding='utf-8-sig', newline='') as f:
                reader = csv.DictReader(f)
                cursor = col.find({}, {'_id': 1, 'status': 1, 'location': 1}).sort('_id', 1).batch_size(5000)
                try:
                    for row, doc in itertools.zip_longest(reader, cursor):
                        n += 1
                        if row is None or doc is None:
                            raise RuntimeError(f'{name}: row count mismatch at {n}')
                        location = doc.get('location', {})
                        if (doc['_id'] != int(row['id']) or doc.get('status') != row['status']
                                or location.get('type') != 'Point'
                                or location.get('coordinates') != [float(row['longitude']), float(row['latitude'])]):
                            raise RuntimeError(f'{name}: CSV mismatch at row {n}, id {row["id"]}')
                finally:
                    cursor.close()
            if n != size:
                raise RuntimeError(f'{name}: expected {size}, got {n}')
            manifest[name] = {'count': n, 'source': source.name, 'csv_sha256': digest, 'indexes': indexes}
            print(f'{name}: {n:,} documents, data and indexes PASS', flush=True)
    return manifest


def result_count(query, rows):
    if query == 'Q2':
        return int(rows[0]['total_drivers']) if rows else 0
    return len(rows)


def verify_query(col, query, indexed):
    rows = list(col.aggregate(pipeline(query, indexed)))
    count = result_count(query, rows)
    if query == 'Q2':
        ids = sorted(d['_id'] for d in col.aggregate(pipeline(query, indexed, True)))
    else:
        ids = [d['_id'] for d in rows]
    if len(ids) != count or (query == 'Q1' and count != 10) or (query == 'Q3' and count > 10):
        raise RuntimeError(f'{col.name} {query}: unexpected result count')
    return {'count': count, 'ids': ids}


def plan_stages(node):
    if isinstance(node, dict):
        if isinstance(node.get('stage'), str):
            yield node['stage']
        for value in node.values():
            yield from plan_stages(value)
    elif isinstance(node, list):
        for value in node:
            yield from plan_stages(value)


def explain(db, col, stages):
    raw = db.command('explain', {'aggregate': col.name, 'pipeline': stages, 'cursor': {}},
                     verbosity='executionStats')
    # A standalone aggregation can expose stats at the root or in its cursor stage.
    root = raw
    scope = 'root'
    if 'executionStats' not in root:
        for stage in raw.get('stages', []):
            for key in ('$cursor', '$geoNearCursor'):
                if key in stage and 'executionStats' in stage[key]:
                    root, scope = stage[key], key
                    break
            if 'executionStats' in root:
                break
    if 'executionStats' not in root:
        raise RuntimeError(f'{col.name}: explain executionStats not found')
    stats = root['executionStats']
    winning = root.get('queryPlanner', {}).get('winningPlan', {})
    names = sorted(set(plan_stages(winning)) | set(plan_stages(stats.get('executionStages', {}))))
    agg_stages = raw.get('stages', [])
    estimates = [int(s['executionTimeMillisEstimate']) for s in agg_stages if 'executionTimeMillisEstimate' in s]
    metrics = {
        'execution_time_ms': stats.get('executionTimeMillis', ''),
        'execution_time_scope': scope,
        'pipeline_stage_estimate_ms': max(estimates) if estimates else '',
        'scan_type': '; '.join(names),
        'total_keys_examined': stats['totalKeysExamined'],
        'total_docs_examined': stats['totalDocsExamined'],
        'cursor_n_returned': stats.get('nReturned', ''),
        'pipeline_n_returned': agg_stages[-1].get('nReturned', '') if agg_stages else stats.get('nReturned', ''),
    }
    return raw, metrics


def run_scenario(db, scenario, out, pg_expected):
    indexed = scenario == 'with_index'
    summary, timings, verification = [], [], {}
    print(f'\n========== {scenario.upper()} ==========', flush=True)
    for size in SIZES:
        col = db[collection_name(size, scenario)]
        explain_rows = []
        verification[str(size)] = {}
        print(f'\nDataset: {size:,}', flush=True)
        for query in QUERIES:
            stages = pipeline(query, indexed)
            print(f'  {query}: {WARMUP} warm-up + {MEASURED} measured runs', flush=True)
            v = verify_query(col, query, indexed)
            if v != pg_expected[str(size)][query]:
                raise RuntimeError(f'{col.name} {query}: cross-DBMS result mismatch before timing')
            expected = v['count'] if query == 'Q2' else v['ids']
            def check(rows):
                actual = result_count(query, rows) if query == 'Q2' else [d['_id'] for d in rows]
                if actual != expected:
                    raise RuntimeError(f'{col.name} {query}: result mismatch')
            for _ in range(WARMUP):
                check(list(col.aggregate(stages)))
            samples, counts = [], []
            for run in range(1, MEASURED + 1):
                start = time.perf_counter()
                rows = list(col.aggregate(stages))
                elapsed = (time.perf_counter() - start) * 1000
                check(rows)
                count = result_count(query, rows)
                samples.append(elapsed)
                counts.append(count)
                timings.append({'dataset_size': size, 'query': query, 'run': run, 'elapsed_ms': round(elapsed, 9)})
            if len(set(counts)) != 1:
                raise RuntimeError(f'{col.name} {query}: count varies across runs')
            summary.append({'database': 'MongoDB', 'dataset_size': size, 'query': query,
                            'warmup_runs': WARMUP, 'measured_runs': MEASURED,
                            **statistics_ms(samples),
                            'final_results': counts[0]})
            raw, metrics = explain(db, col, stages)
            save_json(out / scenario / f'explain_{size}_{query}.json', raw)
            if indexed and not metrics['total_keys_examined']:
                print(f'NOTE: {col.name} {query}: index exists but no keys examined', flush=True)
            if not indexed and metrics['total_keys_examined']:
                print(f'NOTE: {col.name} {query}: baseline examined non-spatial index keys', flush=True)
            explain_rows.append({'query': query, 'dataset_size': size, **metrics,
                                 'final_results': counts[0], 'plan_json': json_util.dumps(raw)})
            if verify_query(col, query, indexed) != v or v['count'] != counts[0]:
                raise RuntimeError(f'{col.name} {query}: verification count mismatch')
            verification[str(size)][query] = v
            print(f'  {query}: median={statistics.median(samples):.3f} ms; count={v["count"]:,}', flush=True)
        write_csv(out / scenario / f'explain_{"100k" if size == 100000 else "1m"}.csv', explain_rows)
    write_csv(out / scenario / 'summary.csv', summary)
    write_csv(out / scenario / 'timings.csv', timings)
    save_json(out / f'verification_{scenario}.json', verification)
    return verification


def mongo_settings(client):
    values = {}
    for name in ('internalQueryFrameworkControl','internalQueryMaxBlockingSortMemoryUsageBytes','allowDiskUseByDefault'):
        try:
            values[name] = client.admin.command({'getParameter':1, name:1}).get(name)
        except Exception as e:
            values[name] = {'unavailable':type(e).__name__}
    try:
        status = client.admin.command('serverStatus')
        cache = status.get('wiredTiger',{}).get('cache',{})
        values['storage_engine'] = status.get('storageEngine',{}).get('name')
        values['wiredtiger_cache_max_bytes'] = cache.get('maximum bytes configured')
    except Exception as e:
        values['serverStatus'] = {'unavailable':type(e).__name__}
    return values


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--postgres-results', type=Path, required=True,
                        help='Exact new PostgreSQL results directory')
    parser.add_argument('--reverse', action='store_true')
    parser.add_argument('--prepare', action='store_true',
                        help='Create missing collections from CSV before validation; never replace existing data')
    args = parser.parse_args()
    order = scenario_order(args.reverse)
    pgdir = args.postgres_results.resolve()
    pgmeta = json.loads((pgdir/'metadata.json').read_text(encoding='utf-8-sig'))
    required = {'benchmark_version':VERSION,'shared_sha256':embedded_shared_sha256(),
                'verification_passed':True,'reference_longitude':LON,'reference_latitude':LAT,
                'mongodb_earth_radius':EARTH_RADIUS,'target_radius_m':RADIUS,
                'warmup_runs':WARMUP,'measured_runs':MEASURED,'scenario_order':list(order),
                'dataset_sizes':list(SIZES),'query_order':list(QUERIES)}
    for key, expected in required.items():
        if pgmeta.get(key) != expected:
            raise RuntimeError(f'PostgreSQL metadata mismatch: {key}')
    pg = {s:json.loads((pgdir/f'verification_{s}.json').read_text(encoding='utf-8-sig')) for s in SCENARIOS}
    for size in SIZES:
        for q in QUERIES:
            if pg['without_index'][str(size)][q] != pg['with_index'][str(size)][q]:
                raise RuntimeError(f'PostgreSQL verification failed: {size} {q}')
    out = ROOT/'results'/'mongodb_final'/datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    out.mkdir(parents=True, exist_ok=False)
    with MongoClient(os.getenv('MONGODB_URI','mongodb://127.0.0.1:27017/'),serverSelectionTimeoutMS=10000) as client:
        client.admin.command('ping')
        db = client[DB_NAME]
        info = client.server_info()
        if args.prepare:
            prepare_missing_collections(db, pgmeta)
        manifest = validate_data(db)
        for size in SIZES:
            for scenario in SCENARIOS:
                if manifest[collection_name(size,scenario)]['csv_sha256'] != pgmeta['datasets'][str(size)]['csv_sha256']:
                    raise RuntimeError(f'CSV hash mismatch: {size} {scenario}')
        metadata = {**common_metadata(order,__file__,'dbms-mongo'),
                    'source_layout':'standalone','shared_source_kind':'embedded',
                    'shared_sha256':embedded_shared_sha256(),
                    'pymongo':pymongo_version,'mongodb':info['version'],
                    'postgresql_results':str(pgdir),'postgresql_metadata_sha256':sha256(pgdir/'metadata.json'),
                    'postgresql_verification_sha256':{s:sha256(pgdir/f'verification_{s}.json') for s in SCENARIOS},
                    'collections':manifest,'settings':mongo_settings(client),
                    'query_methods':{'Q1/Q3':'geoNear with index; spherical cosine without index','Q2':'geoWithin centerSphere + count in both scenarios'},
                    'pipelines':{s:{q:pipeline(q,s=='with_index') for q in QUERIES} for s in SCENARIOS}}
        save_json(out/'metadata.json',metadata)
        results = {s:run_scenario(db,s,out,pg[s]) for s in order}
    checks = {str(size):{q:{'mongodb_internal':results['without_index'][str(size)][q]==results['with_index'][str(size)][q],
            **{f'cross_dbms_{s}':results[s][str(size)][q]==pg[s][str(size)][q] for s in SCENARIOS}}
            for q in QUERIES} for size in SIZES}
    ok = all(v for group in checks.values() for q in group.values() for v in q.values())
    save_json(out/'verification_summary.json',checks)
    metadata.update({'finished_at_utc':utc_now(),'verification_passed':ok})
    save_json(out/'metadata.json',metadata)
    print('Results saved to:',out)
    return 0 if ok else 2


if __name__ == '__main__':
    raise SystemExit(main())
