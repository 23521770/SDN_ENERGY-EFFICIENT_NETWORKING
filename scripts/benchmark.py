"""24 independent trials: (10%, 40%, 75%, step) x 2 modes x 3 repeats.

No Mininet import or measurements occur in --plan mode. Failed trials retain
raw logs and explicit failure records, never invented measurement values.
"""
import argparse
import csv
import json
import math
from pathlib import Path
import re
import signal
import statistics
import subprocess
import sys
import time
from scripts.runtime import ROOT, preflight, start_controller, stop_process
from controller import config as cfg


def trial_plan():
    return [dict(id='{}-{}-{}'.format(scenario, mode, repeat), scenario=scenario,
                 mode=mode, repeat=repeat)
            for scenario in ('low', 'medium', 'high', 'step')
            for repeat in range(1, 4) for mode in ('baseline', 'energy')]


def phases(scenario, duration):
    if scenario == 'step':
        return [(10, duration // 3), (75, duration // 3), (10, duration - 2 * (duration // 3))]
    return [(dict(low=10, medium=40, high=75)[scenario], duration)]


def udp_result(data):
    if 'error' in data:
        raise RuntimeError(data['error'])
    end = data['end']
    result = end.get('sum_received') or end.get('sum')
    if not result or not all(k in result for k in ('bytes', 'seconds', 'lost_packets', 'packets')):
        raise RuntimeError('iperf3 receiver JSON lacks UDP delivery/loss counters')
    return result


def power_window(file, start, end):
    with Path(file).open(newline='') as stream:
        rows = list(csv.DictReader(stream))
    joules = covered = active_integral = 0.0
    for left, right in zip(rows, rows[1:]):
        t0, t1 = float(left['timestamp']), float(right['timestamp'])
        dt = max(0, min(t1, end) - max(t0, start))
        if not dt or t1 - t0 > cfg.STALE_AFTER or not left['power_w'] or left['session'] != right['session']:
            continue
        power = float(left['power_w'])
        if not math.isfinite(power):
            continue
        joules += power * dt
        covered += dt
        active_integral += float(left['active_links']) * dt
    duration = end - start
    return dict(energy_j=joules if covered >= duration - 0.1 else None,
                energy_observed_j=joules, energy_coverage=covered / duration,
                active_links_mean=active_integral / covered if covered else None)


def run_trial(trial, directory, duration, warmup):
    from topology.topology import build_network, start_network
    controller = net = ping = server = client = None
    directory.mkdir(parents=True)
    result = dict(trial, status='failed', duration_s=duration)
    try:
        controller, _ = start_controller(directory, trial['mode'])
        net = build_network()
        start_network(net)
        # Equal settling period in both modes; excludes startup from energy.
        time.sleep(warmup)
        source, destination = net.get('h1'), net.get('h4')
        ping_file = (directory / 'ping.txt').open('w')
        ping = source.popen(['ping', '-n', '-i', '0.2', destination.IP()], stdout=ping_file,
                            stderr=subprocess.STDOUT)
        ping_file.close()
        start = time.time()
        receivers = []
        for index, (rate, seconds) in enumerate(phases(trial['scenario'], duration)):
            server_path = directory / ('iperf-server-{}.json'.format(index))
            with server_path.open('w') as stream:
                server = destination.popen(['iperf3', '-s', '-1', '-J', '-p', '5201'], stdout=stream,
                                           stderr=subprocess.STDOUT)
            time.sleep(0.5)
            with (directory / ('iperf-client-{}.json'.format(index))).open('w') as stream:
                client = source.popen(['iperf3', '-c', destination.IP(), '-u', '-b', str(rate) + 'M',
                                       '-t', str(seconds), '-J', '-p', '5201'], stdout=stream,
                                      stderr=subprocess.STDOUT)
                if client.wait(timeout=seconds + 20) != 0:
                    raise RuntimeError('iperf3 client failed')
            if server.wait(timeout=15) != 0:
                raise RuntimeError('iperf3 receiver failed')
            receivers.append(udp_result(json.loads(server_path.read_text())))
        end = time.time()
        ping.send_signal(signal.SIGINT)
        ping.wait(timeout=5)
        text = (directory / 'ping.txt').read_text()
        rtt = re.search(r'=\s*([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)\s*ms', text)
        loss = re.search(r'([\d.]+)% packet loss', text)
        if not rtt or not loss:
            raise RuntimeError('No valid ping summary')
        seconds = sum(r['seconds'] for r in receivers)
        packets = sum(r['packets'] for r in receivers)
        if seconds <= 0 or packets <= 0:
            raise RuntimeError('No valid receiver measurement interval')
        result.update(start=start, end=end,
                      throughput_mbps=sum(r['bytes'] for r in receivers) * 8 / seconds / 1e6,
                      udp_loss_percent=100 * sum(r['lost_packets'] for r in receivers) / packets,
                      rtt_mean_ms=float(rtt[2]), ping_loss_percent=float(loss[1]))
        # Obtain the sample that brackets the end of the measurement window.
        time.sleep(cfg.MONITOR_INTERVAL + 1)
        result.update(power_window(directory / 'power.csv', start, end))
        events = [json.loads(line) for line in (directory / 'events.jsonl').read_text().splitlines()]
        for reason in ('SLEEP', 'WAKE'):
            result[reason.lower() + '_count'] = sum(e['reason'] == reason and start <= e['timestamp'] <= end for e in events)
        result['final_ping_loss_percent'] = net.pingAll(timeout='2')
        result['status'] = 'ok' if result['energy_j'] is not None and result['final_ping_loss_percent'] == 0 else 'incomplete'
    except Exception as exc:
        result['error'] = str(exc)
    finally:
        for process in (client, server, ping):
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        if net is not None:
            net.stop()
        stop_process(controller)
        (directory / 'result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    return result


def write_summary(root, results):
    keys = sorted({key for row in results for key in row})
    with (root / 'summary.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        writer.writerows(results)
    comparison = []
    for scenario in ('low', 'medium', 'high', 'step'):
        row = dict(scenario=scenario)
        for mode in ('baseline', 'energy'):
            samples = [r for r in results if r['scenario'] == scenario and r['mode'] == mode and r['status'] == 'ok']
            row[mode + '_valid_runs'] = len(samples)
            for metric in ('energy_j', 'throughput_mbps', 'rtt_mean_ms', 'udp_loss_percent', 'active_links_mean'):
                values = [r[metric] for r in samples]
                row[mode + '_' + metric + '_mean'] = statistics.mean(values) if values else None
                row[mode + '_' + metric + '_std'] = statistics.stdev(values) if len(values) > 1 else None
        base, optimized = row['baseline_energy_j_mean'], row['energy_energy_j_mean']
        row['saving_percent'] = 100 * (base - optimized) / base if base and optimized is not None and row['baseline_valid_runs'] == row['energy_valid_runs'] == 3 else None
        comparison.append(row)
    with (root / 'comparison.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(comparison[0]))
        writer.writeheader()
        writer.writerows(comparison)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--plan', action='store_true')
    parser.add_argument('--duration', type=int, default=180)
    parser.add_argument('--warmup', type=int, default=45)
    args = parser.parse_args()
    if args.duration < 90 or args.warmup < 35:
        parser.error('duration >= 90 and warmup >= 35 are required for cooldown and sampling')
    trials = trial_plan()
    if args.plan:
        print(json.dumps(dict(trials=trials, count=len(trials), duration=args.duration, warmup=args.warmup), indent=2))
        return
    preflight()
    root = ROOT / 'results' / ('benchmark-' + time.strftime('%Y%m%d-%H%M%S'))
    root.mkdir(parents=True, exist_ok=False)
    (root / 'manifest.json').write_text(json.dumps(dict(trials=trials, duration=args.duration,
        warmup=args.warmup, capacity_mbps=cfg.LINK_CAPACITY_MBPS, spec=cfg.SPEC_VERSION), indent=2))
    results = []
    for index, trial in enumerate(trials, 1):
        print('{}/24 {}'.format(index, trial['id']), flush=True)
        results.append(run_trial(trial, root / trial['id'], args.duration, args.warmup))
        write_summary(root, results)
    print('Results:', root)
    if any(r['status'] != 'ok' for r in results):
        sys.exit('Some trials failed or have incomplete energy coverage; inspect summary.csv')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
