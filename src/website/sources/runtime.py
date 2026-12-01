"""Start, stop or inspect the local website and its Kafka sources."""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

from src.website.api import business
from src.website.catalog import load_catalog

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / '.cache' / 'sources'
COMPOSE = ['docker', 'compose', '-f', str(ROOT / 'config/docker/compose.website.yml')]
CONNECT = 'http://127.0.0.1:8083'
CONNECTOR_CONFIG = ROOT / 'config/website/kafka/business-connector.json'
PROCESSES = {
    'api': 'src.website.api.server',
    'observer': 'src.website.sources.observer',
    'web': 'src.website.web.serve',
}
HEALTH = {
    'API': 'http://127.0.0.1:8000/health',
    'website': 'http://127.0.0.1:8081/',
    'Collector': 'http://127.0.0.1:9091/health',
}


def read_connector_config():
    return json.loads(CONNECTOR_CONFIG.read_text(encoding='utf-8'))


def wait_for(description, probe, timeout=180):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            result = probe()
            if result:
                return result
        except (httpx.HTTPError, OSError) as exc:
            last = exc
        time.sleep(1)
    raise RuntimeError(f'Timeout waiting for {description}: {last or "not ready"}')


def connector_ready():
    response = httpx.get(f'{CONNECT}/connectors/cdp-business/status', timeout=5)
    if response.status_code != 200:
        return False
    state = response.json()
    tasks = state.get('tasks', [])
    if any(t['state'] == 'FAILED' for t in tasks):
        raise RuntimeError(json.dumps(state, indent=2))
    return state['connector']['state'] == 'RUNNING' and tasks and all(t['state'] == 'RUNNING' for t in tasks)


def alive(name, pid):
    try:
        os.kill(pid, 0)
        # Check identity as PID files can outlive processes or be reused.
        command = subprocess.check_output(['ps', '-p', str(pid), '-o', 'command='], text=True)
        return f'-m {PROCESSES[name]}' in command
    except (OSError, subprocess.CalledProcessError):
        return False


def process_pid(name):
    try:
        pid = int((STATE / f'{name}.pid').read_text())
    except (FileNotFoundError, ValueError):
        return None
    return pid if pid > 0 and alive(name, pid) else None


def start_process(name):
    if process_pid(name):
        return
    with (STATE / f'{name}.log').open('a') as log:
        process = subprocess.Popen(
            [sys.executable, '-m', PROCESSES[name]], cwd=ROOT, stdout=log,
            stderr=subprocess.STDOUT, start_new_session=True,
        )
    (STATE / f'{name}.pid').write_text(str(process.pid))


def stop_processes():
    for name in PROCESSES:
        pid = process_pid(name)
        if pid:
            os.kill(pid, signal.SIGTERM)
            deadline = time.monotonic() + 15
            while alive(name, pid) and time.monotonic() < deadline:
                time.sleep(.2)
            if alive(name, pid):
                raise RuntimeError(f'{name} did not stop. See {STATE / f"{name}.log"}')
        (STATE / f'{name}.pid').unlink(missing_ok=True)


def start():
    subprocess.run([*COMPOSE, 'up', '-d', '--wait', '--wait-timeout', '180',
                    'kafka', 'topics', 'schemas', 'collector', 'enrich', 'business-db'], check=True)
    business.seed_catalog(load_catalog())
    subprocess.run([*COMPOSE, 'up', '-d', 'connect'], check=True)
    wait_for('Kafka Connect', lambda: httpx.get(f'{CONNECT}/connector-plugins', timeout=5).is_success)
    response = httpx.put(f'{CONNECT}/connectors/cdp-business/config', json=read_connector_config(), timeout=30)
    response.raise_for_status()
    wait_for('Debezium task', connector_ready)
    for name in PROCESSES:
        start_process(name)
    for name, url in HEALTH.items():
        wait_for(name, lambda url=url: httpx.get(url, timeout=3).is_success)
    for name in PROCESSES:
        if not process_pid(name):
            raise RuntimeError(f'{name} exited. See {STATE / f"{name}.log"}')
    print('Web: http://127.0.0.1:8081/ | API: http://127.0.0.1:8000/docs')
    print(f'Logs: {STATE}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['up', 'down', 'status'])
    args = parser.parse_args()
    STATE.mkdir(parents=True, exist_ok=True)
    if args.action == 'up':
        start()
    elif args.action == 'down':
        stop_processes()
        subprocess.run([*COMPOSE, 'down'], check=True)  # Keep named volumes.
    else:
        subprocess.run([*COMPOSE, 'ps', '-a'], check=True)
        for name in PROCESSES:
            print(f'{name}: {"running" if process_pid(name) else "stopped"}')


if __name__ == '__main__':
    main()
