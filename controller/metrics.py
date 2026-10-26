"""Counter deltas and model energy; independent of Ryu for reproducible tests."""
import math
from controller import config as cfg


class CounterRates:
    def __init__(self):
        self.previous = {}

    def update(self, key, now, *counters):
        old = self.previous.pop(key, None)
        if not math.isfinite(now) or any(c < 0 for c in counters):
            return None
        self.previous[key] = (now, counters)
        if old is None or now <= old[0] or now - old[0] > cfg.STALE_AFTER or len(counters) != len(old[1]):
            return None
        delta = [a - b for a, b in zip(counters, old[1])]
        if any(d < 0 for d in delta):
            return None
        return tuple(d * 8 / (now - old[0]) / 1e6 for d in delta)


def link_power(state, utilization=None):
    if state == 'SLEEP':
        return cfg.P_SLEEP
    if state != 'ACTIVE' or utilization is None or not math.isfinite(utilization):
        return None
    return cfg.P_IDLE + (cfg.P_MAX - cfg.P_IDLE) * min(1.0, max(0.0, utilization))


class EnergyMeter:
    """Integrate left-endpoint samples; gaps are invalid, never zero energy."""
    def __init__(self):
        self.previous = None
        self.joules = 0.0
        self.covered_seconds = 0.0

    def update(self, now, power):
        if self.previous is not None:
            t, p = self.previous
            dt = now - t
            if p is not None and 0 < dt <= cfg.STALE_AFTER:
                self.joules += p * dt
                self.covered_seconds += dt
        self.previous = (now, power)
        return self.joules
