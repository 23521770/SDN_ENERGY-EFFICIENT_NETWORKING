#!/usr/bin/env bash
set -Eeuo pipefail

# Usage:
#   ./traffic_test.sh low [duration_seconds]
#   ./traffic_test.sh high [duration_seconds]
#   ./traffic_test.sh both [duration_seconds]

SCENARIO="${1:-}"
DURATION="${2:-30}"

case "$SCENARIO" in
  low)  SCENARIOS=(low) ;;
  high) SCENARIOS=(high) ;;
  both) SCENARIOS=(low high) ;;
  *)
    echo "Usage: $0 {low|high|both} [duration_seconds]"
    exit 1
    ;;
esac

if ! [[ "$DURATION" =~ ^[0-9]+$ ]] || (( DURATION < 1 )); then
  echo "Error: duration must be a positive integer."
  exit 1
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="${TRAFFIC_TEST_PYTHON:-$(command -v python)}"
TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
OUTDIR="$ROOT/results/traffic-test-$TIMESTAMP"
mkdir -p "$OUTDIR"

if [[ "$EUID" -ne 0 ]]; then
  echo "Run with sudo using the active sdn-venv Python:"
  echo "sudo env TRAFFIC_TEST_PYTHON=\"$PYTHON\" \"$ROOT/traffic_test.sh\" $SCENARIO $DURATION"
  echo "This command is informational; re-run with sudo after reviewing it."
  exit 1
fi

export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

"$PYTHON" - "$ROOT" "$OUTDIR" "$DURATION" "${SCENARIOS[@]}" <<'PY'
import json
import signal
import subprocess
import sys
import time
from pathlib import Path

root = Path(sys.argv[1])
outdir = Path(sys.argv[2])
duration = int(sys.argv[3])
scenarios = sys.argv[4:]

sys.path.insert(0, str(root))

from scripts.runtime import preflight, start_controller, stop_process
from topology.topology import build_network, start_network

rates = {"low": 10, "high": 75}
results = []
controller = net = None
processes = []

def stop_child(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

try:
    preflight()
    controller, env = start_controller(outdir, "energy")
    net = build_network()
    start_network(net)

    source = net.get("h1")
    destination = net.get("h4")

    for scenario in scenarios:
        rate = rates[scenario]
        scenario_dir = outdir / scenario
        scenario_dir.mkdir(parents=True, exist_ok=True)
        client_json = scenario_dir / "client.json"
        server_json = scenario_dir / "server.json"
        log_path = scenario_dir / "traffic.log"
        result_path = scenario_dir / "result.json"
        record = {
            "scenario": scenario,
            "rate_mbps_target": rate,
            "duration_seconds": duration,
            "source": source.name,
            "destination": destination.name,
            "status": "failed",
        }

        server = client = None
        started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        try:
            with server_json.open("w") as stream:
                server = destination.popen(
                    ["iperf3", "-s", "-1", "-J", "-p", "5201"],
                    stdout=stream, stderr=subprocess.STDOUT
                )
            time.sleep(0.5)

            with client_json.open("w") as stream:
                client = source.popen(
                    ["iperf3", "-c", destination.IP(), "-u", "-b",
                     str(rate) + "M", "-t", str(duration), "-J", "-p", "5201"],
                    stdout=stream, stderr=subprocess.STDOUT
                )
                client_rc = client.wait(timeout=duration + 20)

            server_rc = server.wait(timeout=15)
            if client_rc != 0:
                raise RuntimeError("iperf3 client exited with code {}".format(client_rc))
            if server_rc != 0:
                raise RuntimeError("iperf3 server exited with code {}".format(server_rc))

            client_data = json.loads(client_json.read_text())
            server_data = json.loads(server_json.read_text())
            end_data = server_data.get("end", {})
            udp = end_data.get("sum", {})
            if not udp:
                udp = end_data.get("sum_received", {})

            # iperf3 3.9 receiver summary may report zero throughput.
            # Calculate average throughput from non-empty receiver intervals.
            intervals = server_data.get("intervals", [])
            receiver_intervals = [
                item.get("sum", {})
                for item in intervals
                if item.get("sum", {}).get("seconds", 0) > 0
                and item.get("sum", {}).get("sender") is False
            ]
            total_bytes = sum(item.get("bytes", 0) for item in receiver_intervals)
            total_seconds = sum(item.get("seconds", 0) for item in receiver_intervals)

            if total_seconds > 0:
                receiver_mbps = total_bytes * 8 / total_seconds / 1e6
            else:
                receiver_mbps = udp.get("bits_per_second", 0) / 1e6

            if not udp:
                raise RuntimeError("No valid receiver summary in server JSON")

            record.update({
                "status": "ok",
                "started_at": started,
                "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "receiver_mbps": round(receiver_mbps, 3),
                "lost_packets": udp.get("lost_packets"),
                "packets": udp.get("packets"),
                "lost_percent": udp.get("lost_percent"),
                "client_json": str(client_json),
                "server_json": str(server_json),
            })
            log_path.write_text(
                "scenario={}\ntarget_mbps={}\nduration_seconds={}\n"
                "receiver_mbps={}\nlost_packets={}\npackets={}\n"
                "lost_percent={}\nstatus=ok\n".format(
                    scenario, rate, duration, record["receiver_mbps"],
                    record["lost_packets"], record["packets"],
                    record["lost_percent"]
                )
            )
        except Exception as exc:
            record["error"] = str(exc)
            log_path.write_text(
                "scenario={}\ntarget_mbps={}\nduration_seconds={}\n"
                "status=failed\nerror={}\n".format(scenario, rate, duration, exc)
            )
            raise
        finally:
            stop_child(client)
            stop_child(server)
            result_path.write_text(json.dumps(record, indent=2))

        results.append(record)
        print("{}: target={} Mbps, receiver={} Mbps, loss={}%, status={}".format(
            scenario, rate, record["receiver_mbps"],
            record["lost_percent"], record["status"]
        ), flush=True)

finally:
    for proc in processes:
        stop_child(proc)
    if net is not None:
        net.stop()
    stop_process(controller)
    (outdir / "summary.json").write_text(json.dumps(results, indent=2))

print("Results saved to {}".format(outdir))
PY
