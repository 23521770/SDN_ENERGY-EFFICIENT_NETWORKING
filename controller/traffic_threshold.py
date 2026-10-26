"""Instantaneous load labels; consecutive low samples provide temporal hysteresis."""
from controller import config as cfg


class TrafficThreshold:
    def __init__(self, capacity_mbps=cfg.LINK_CAPACITY_MBPS, window_size=1):
        self.capacity_mbps = capacity_mbps
        self.states = {}
        self.low_counts = {}

    def classify(self, previous, utilization):
        if utilization < cfg.LOW_UTIL_THRESHOLD:
            return 'LOW'
        if utilization > cfg.HIGH_UTIL_THRESHOLD:
            return 'HIGH'
        return 'MEDIUM'

    def update(self, switch, port, rx_mbps, tx_mbps):
        key = (switch, port)
        traffic = max(rx_mbps, tx_mbps)
        utilization = traffic / self.capacity_mbps
        previous = self.states.get(key)
        state = self.classify(previous, utilization)
        self.states[key] = state
        self.low_counts[key] = self.low_counts.get(key, 0) + 1 if state == 'LOW' else 0
        return dict(switch=switch, port=port, traffic_mbps=traffic,
                    utilization=utilization, state=state, previous_state=previous,
                    low_confirmed=self.low_counts[key] >= cfg.LOW_LOAD_SAMPLES,
                    changed=previous is not None and previous != state)

    def remove_switch(self, switch):
        for key in list(self.states):
            if key[0] == switch:
                self.states.pop(key, None)
                self.low_counts.pop(key, None)
