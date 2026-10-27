"""Owned-process lifecycle and Linux lab preflight."""
import importlib.util
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def preflight():
    if not sys.platform.startswith('linux'):
        raise RuntimeError('Mininet/OVS experiments require Linux; use --plan on other platforms')
    if os.geteuid() != 0:
        raise RuntimeError('Run the lab script with sudo using the Python environment containing Ryu')
    missing = [name for name in ('iperf3', 'arping', 'ovs-ofctl', 'ovs-vsctl', 'ping') if not shutil.which(name)]
    missing += [name for name in ('mininet', 'ryu', 'flask', 'networkx') if importlib.util.find_spec(name) is None]
    if missing:
        raise RuntimeError('Missing dependencies: ' + ', '.join(missing))
    subprocess.run(['ovs-vsctl', 'show'], check=True, capture_output=True, timeout=10)
    existing = subprocess.run(['ovs-vsctl', 'list-br'], check=True, capture_output=True,
                              text=True, timeout=10).stdout.splitlines()
    if set(existing) & {'s1', 's2', 's3', 's4'}:
        raise RuntimeError('Existing s1-s4 OVS bridges found; clean up your previous lab first')
    # Refuse to take over another lab/controller session.
    for port in (6653, 5000):
        with socket.socket() as sock:
            if sock.connect_ex(('127.0.0.1', port)) == 0:
                raise RuntimeError('Port {} already in use; stop the existing lab first'.format(port))


def start_controller(output, mode):
    output.mkdir(parents=True, exist_ok=True)
    env = dict(
    os.environ,
    SDN_MODE=mode,
    SDN_RESULTS_DIR=str(output.resolve()),
    PYTHONPATH=str(ROOT) + os.pathsep + os.environ.get("PYTHONPATH", "")
)
    log = (output / 'controller.log').open('w', encoding='utf-8')
    process = subprocess.Popen([sys.executable, '-m', 'ryu.cmd.manager', '--observe-links',
                                '--ofp-tcp-listen-port', '6653', 'controller/energy_routing.py'],
                               cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                               start_new_session=True)
    log.close()
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError('Controller exited; inspect ' + str(output / 'controller.log'))
            with socket.socket() as sock:
                if sock.connect_ex(('127.0.0.1', 6653)) == 0:
                    return process, env
            time.sleep(0.2)
        raise RuntimeError('Controller startup timeout')
    except Exception:
        stop_process(process)
        raise


def stop_process(process):
    if process is None or process.poll() is not None:
        return
    os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=3)
