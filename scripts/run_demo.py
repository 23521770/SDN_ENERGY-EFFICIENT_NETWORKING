"""One-command interactive lab; only terminates processes it starts."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import time
from scripts.runtime import ROOT, preflight, start_controller, stop_process


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=['baseline', 'energy'], default='energy')
    parser.add_argument('--interactive', action='store_true', help='Open CLI instead of running the automatic workload')
    args = parser.parse_args()
    preflight()
    from topology.topology import build_network, start_network
    from mininet.cli import CLI
    output = ROOT / 'results' / ('demo-' + time.strftime('%Y%m%d-%H%M%S'))
    controller = dashboard = net = None
    try:
        controller, env = start_controller(output, args.mode)
        with (output / 'dashboard.log').open('w') as log:
            dashboard = subprocess.Popen([sys.executable, '-m', 'controller.dashboard'], cwd=ROOT,
                                         env=env, stdout=log, stderr=subprocess.STDOUT,
                                         start_new_session=True)
        net = build_network()
        start_network(net)
        print('Dashboard: http://127.0.0.1:5000 | Results:', output)
        if args.interactive:
            print('Use pingall, iperf3, or link commands. See docs/technical_v1.md.')
            CLI(net)
        else:
            from scripts.traffic_demo import automatic_demo
            automatic_demo(net, output, args.mode)
    finally:
        try:
            if net is not None:
                net.stop()
        finally:
            try:
                stop_process(dashboard)
            finally:
                stop_process(controller)


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
