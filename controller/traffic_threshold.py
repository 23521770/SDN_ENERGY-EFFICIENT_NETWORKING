
# controller/traffic_threshold.py
# Phan loai tai mang bang Moving Average + Hysteresis

from collections import defaultdict, deque


class TrafficThreshold:
    def __init__(
        self,
        capacity_mbps=10.0,
        window_size=3
    ):
        self.capacity_mbps = capacity_mbps
        self.window_size = window_size

        # Luu lich su utilization tung port
        self.history = defaultdict(
            lambda: deque(maxlen=self.window_size)
        )

        # Trang thai tung port
        self.states = {}

    def classify(self, previous, utilization):
        """
        utilization: gia tri tu 0 den 1
        Hysteresis:
        LOW -> MEDIUM: >= 25%
        MEDIUM -> LOW: < 15%
        MEDIUM -> HIGH: >= 75%
        HIGH -> MEDIUM: < 65%
        """

        if previous == "LOW":
            if utilization >= 0.75:
                return "HIGH"
            if utilization >= 0.25:
                return "MEDIUM"
            return "LOW"

        if previous == "HIGH":
            if utilization < 0.15:
                return "LOW"
            if utilization < 0.65:
                return "MEDIUM"
            return "HIGH"

        # MEDIUM / initial
        if utilization < 0.20:
            return "LOW"
        if utilization > 0.70:
            return "HIGH"
        return "MEDIUM"

    def update(self, switch, port, rx_mbps, tx_mbps):
        key = (switch, port)

        # Lay chieu co tai lon hon
        traffic = max(rx_mbps, tx_mbps)

        utilization = (
            traffic / self.capacity_mbps
        )

        self.history[key].append(utilization)

        average = (
            sum(self.history[key])
            / len(self.history[key])
        )

        previous = self.states.get(key)

        current = self.classify(
            previous, average
        )

        self.states[key] = current

        return {
            "switch": switch,
            "port": port,
            "traffic_mbps": traffic,
            "utilization": average,
            "state": current,
            "previous_state": previous,
            "changed": (
                previous is not None
                and previous != current
            )
        }

    def remove_switch(self, switch):
        for key in list(self.states):
            if key[0] == switch:
                del self.states[key]
                self.history.pop(key, None)
