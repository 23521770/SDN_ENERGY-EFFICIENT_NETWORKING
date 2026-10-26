"""Controller snapshot reader and historical CSV inspection helpers."""
import csv
import math
import os
import json
import time

if __package__:
    from .config import LINK_CAPACITY_MBPS, STALE_AFTER
else:
    from config import LINK_CAPACITY_MBPS, STALE_AFTER

# Host-facing ports are port 1. Keep these aligned with topology/topology.py.
DEFAULT_LINKS = [
    dict(id="s1-s2", src="s1", dst="s2", dpid1=1, port1=2, capacity=LINK_CAPACITY_MBPS),
    dict(id="s1-s3", src="s1", dst="s3", dpid1=1, port1=3, capacity=LINK_CAPACITY_MBPS),
    dict(id="s2-s4", src="s2", dst="s4", dpid1=2, port1=3, capacity=LINK_CAPACITY_MBPS),
    dict(id="s3-s4", src="s3", dst="s4", dpid1=3, port1=3, capacity=LINK_CAPACITY_MBPS),
]


def read_traffic(energy_file, fallback_file):
    """Normalize switch IDs and use the busiest direction, as the controller does.

    Missing/malformed records stay unavailable, rather than reporting idle.
    Historical CSV values are samples, not proof of current port state.
    """
    target = energy_file if os.path.exists(energy_file) else fallback_file
    records = {}
    try:
        with open(target, encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                try:
                    switch = str(row.get("dpid") or row.get("switch") or "").strip()
                    dpid = int(switch[1:] if switch.startswith("s") else switch)
                    port = int(row.get("port_no") or row.get("port") or "")
                except (ValueError, TypeError):
                    continue
                key = "{}-{}".format(dpid, port)
                try:
                    if "rx_mbps" in row or "tx_mbps" in row:
                        values = [float(row[name]) for name in ("rx_mbps", "tx_mbps")]
                    else:
                        values = [float(row.get("mbps") or row.get("total_mbps"))]
                    if not all(math.isfinite(v) and v >= 0 for v in values):
                        raise ValueError("Invalid traffic")
                    records[key] = max(values)
                except (ValueError, TypeError, KeyError):
                    records.pop(key, None)
    except OSError:
        return {}
    return records


def read_state(filename, now=None):
    """Only confirmed controller telemetry can supply live state or power."""
    now = time.time() if now is None else now
    try:
        with open(filename, encoding='utf-8') as stream:
            data = json.load(stream)
        age = now - float(data['timestamp'])
        if not math.isfinite(age) or age < 0 or age > STALE_AFTER:
            raise ValueError('Stale controller data')
        if data.get('model') != 'logical_links_v1.0' or len(data['links']) != 4:
            raise ValueError('Unsupported telemetry')
        data['stale'] = False
        data['age_seconds'] = round(age, 1)
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return dict(stale=True, ready=False, links=[], events=[], total_power_w=None,
                    energy_j=None, message='Controller data missing or older than 15 seconds')
