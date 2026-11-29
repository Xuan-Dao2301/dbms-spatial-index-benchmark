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
