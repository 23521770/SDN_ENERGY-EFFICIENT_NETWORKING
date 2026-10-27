"""Low -> high -> low multi-flow workload that can benefit from wake-up.
Choose a degree-one source in the sleeping tree, then send to its two original
neighbors. Waking the missing edge permits two independent 75 Mbps routes.
This illustrative workload is separate from the fixed 24-run comparison.
"""
import json
import subprocess
import time
from controller.config import DIAMOND_LINKS
from scripts.connectivity import PingProbe, ping_summary
def automatic_demo(net, output, mode):
    deadline = time.monotonic() + 70
    confirmed = False
    while time.monotonic() < deadline:
        try:
            state = json.loads((output / 'state.json').read_text())
            if state.get('ready'):
                confirmed = True
                break
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(1)
    if not confirmed:
        raise RuntimeError('Controller did not confirm ready state within 70 seconds')
    started = time.time()
    if mode == 'energy':
        sleep_deadline = time.monotonic() + 60
        sleeping = None
        while time.monotonic() < sleep_deadline:
            try:
                state = json.loads((output / 'state.json').read_text())
                sleeping = next(
                    (l for l in state['links'] if l['status'] == 'SLEEP'), None
                )
                if sleeping:
                    print('Link {} entered SLEEP — selecting source host.'.format(
                        sleeping['id']), flush=True)
                    break
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(1)
        if sleeping is None:
            raise RuntimeError('No link entered SLEEP within 60 s of ready state')
    else:
        sleeping = None
    source_id = int(sleeping['src'][1:]) if sleeping else 1
    neighbors = sorted({b if a == source_id else a for a, b, _, _ in DIAMOND_LINKS
                        if source_id in (a, b)})
    source = net.get('h{}'.format(source_id))
    targets = [net.get('h{}'.format(n)) for n in neighbors]
    (output / 'demo-workload.json').write_text(json.dumps(dict(source=source.name,
        destinations=[h.name for h in targets], phases_mbps_per_flow=[5, 75, 5],
        phase_seconds=55)))
    with PingProbe(source, targets[0], output / 'demo-ping.txt'):
        for phase, rate in enumerate((5, 75, 5)):
            print('Demo phase {}: 2 flows x {} Mbps for 55 seconds'.format(
                phase + 1, rate), flush=True)
            processes = []
            try:
                for index, target in enumerate(targets):
                    port = str(5201 + index)
                    with (output / 'demo-server-{}-{}.json'.format(
                            phase, index)).open('w') as log:
                        processes.append(target.popen(
                            ['iperf3', '-s', '-1', '-J', '-p', port],
                            stdout=log, stderr=subprocess.STDOUT))
                time.sleep(.5)
                for index, target in enumerate(targets):
                    with (output / 'demo-client-{}-{}.json'.format(
                            phase, index)).open('w') as log:
                        processes.append(source.popen(
                            ['iperf3', '-c', target.IP(), '-u', '-b',
                             str(rate) + 'M', '-t', '55', '-J', '-p',
                             str(5201 + index)],
                            stdout=log, stderr=subprocess.STDOUT))
                for process in processes:
                    if process.wait(timeout=70) != 0:
                        raise RuntimeError('Demo iperf3 failed; inspect JSON logs')
            finally:
                for process in processes:
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
        time.sleep(6)
    final_loss = net.pingAll(timeout='2')
    events = [json.loads(line)
              for line in (output / 'events.jsonl').read_text().splitlines()]
    wakes = [e for e in events if e['reason'] == 'WAKE' and e['timestamp'] >= started]
    sleeps = [e for e in events if e['reason'] == 'SLEEP' and e['timestamp'] >= started]
    connectivity = ping_summary((output / 'demo-ping.txt').read_text())
    passed = (connectivity['valid'] and final_loss == 0
              and (mode == 'baseline' or (bool(wakes) and bool(sleeps))))
    (output / 'demo-result.json').write_text(json.dumps(dict(
        passed=bool(passed), final_ping_loss_percent=final_loss,
        wakes=len(wakes), sleeps=len(sleeps), continuous_ping=connectivity), indent=2))
    if not passed:
        raise RuntimeError('Demo acceptance failed: inspect demo-result.json and controller.log')
