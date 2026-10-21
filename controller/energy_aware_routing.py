
# controller/energy_aware_routing.py
# Energy-Aware Routing with Anti-Oscillation
# Python 3.8, Ryu 4.30, OpenFlow 1.3

import csv
import os
import time
from collections import defaultdict

from ryu.controller import ofp_event
from ryu.controller.handler import MAIN_DISPATCHER, set_ev_cls
from ryu.lib import hub
from ryu.lib.packet import ether_types

from controller.dynamic_routing import DynamicRouting
from controller.traffic_threshold import TrafficThreshold


class EnergyAwareRouting(DynamicRouting):

    CAPACITY_MBPS = 10.0
    MONITOR_INTERVAL = 5

    HIGH_THRESHOLD = 0.75
    LOW_THRESHOLD = 0.15

    HIGH_SAMPLES = 3
    LOW_SAMPLES = 6

    MIN_DWELL_TIME = 90
    MAX_PREDICTED_LOAD = 0.90

    def __init__(self, *args, **kwargs):
        super(EnergyAwareRouting, self).__init__(
            *args, **kwargs
        )

        self.threshold = TrafficThreshold(
            capacity_mbps=self.CAPACITY_MBPS,
            window_size=3
        )

        self.previous_stats = {}
        self.port_load = {}
        self.active_paths = {}

        self.high_count = defaultdict(int)
        self.low_count = defaultdict(int)

        self.last_route_change = {}
        self.rerouted_in_episode = set()

        self.last_topology_signature = (
            self.topology_signature
        )
        self.last_evaluation = time.monotonic()

        os.makedirs("results", exist_ok=True)

        self.stats_csv = (
            "results/energy_traffic_stats.csv"
        )
        self.events_csv = (
            "results/energy_routing_events.csv"
        )

        self.ensure_csv(
            self.stats_csv,
            [
                "timestamp", "switch", "port",
                "rx_mbps", "tx_mbps",
                "utilization_percent", "state"
            ]
        )

        self.ensure_csv(
            self.events_csv,
            [
                "timestamp", "source_mac",
                "destination_mac",
                "old_path", "new_path",
                "reason", "load_percent"
            ]
        )

        self.monitor_thread = hub.spawn(
            self.monitor_loop
        )

        self.logger.info(
            "Energy-Aware Routing started"
        )

    # =====================================
    # 1. CSV
    # =====================================

    def ensure_csv(self, filename, header):
        if (
            not os.path.exists(filename)
            or os.path.getsize(filename) == 0
        ):
            with open(filename, "w", newline="") as f:
                csv.writer(f).writerow(header)

    # =====================================
    # 2. Available paths and link loads
    # =====================================

    def available_paths(self, src_mac, dst_mac):
        src = self.hosts.get(src_mac)
        dst = self.hosts.get(dst_mac)

        if not src or not dst:
            return []

        if src["switch"] == dst["switch"]:
            return [[src["switch"]]]

        return self.network.k_shortest_paths(
            src["switch"],
            dst["switch"],
            k=5
        )

    def get_link_load(self, src, dst):
        src_port = self.network.get_port(
            src, dst
        )
        dst_port = self.network.get_port(
            dst, src
        )

        if src_port is None or dst_port is None:
            return None

        a = (src, src_port)
        b = (dst, dst_port)

        if (
            a not in self.port_load
            or b not in self.port_load
        ):
            return None

        return max(
            self.port_load[a],
            self.port_load[b]
        )

    def path_load(self, path):
        if not path:
            return None

        loads = []

        for src, dst in zip(path, path[1:]):
            load = self.get_link_load(
                src, dst
            )

            if load is None:
                return None

            loads.append(load)

        return max(loads) if loads else 0.0

    def predict_candidate_load(
        self, current_path, candidate_path,
        current_load
    ):
        """
        Conservative estimate, not per-flow
        measurement. Shared physical links
        are not charged twice.
        """

        current_links = {
            frozenset((a, b))
            for a, b in zip(
                current_path, current_path[1:]
            )
        }

        predicted = 0.0

        for src, dst in zip(
            candidate_path, candidate_path[1:]
        ):
            link_load = self.get_link_load(
                src, dst
            )

            if link_load is None:
                return None

            link = frozenset((src, dst))

            if link not in current_links:
                link_load += current_load

            predicted = max(
                predicted, link_load
            )

        return predicted

    # =====================================
    # 3. Flow rule management
    # =====================================

    def add_flow(
        self, dp, src_mac, dst_mac, out_port
    ):
        parser = dp.ofproto_parser
        ofp = dp.ofproto

        match = parser.OFPMatch(
            eth_type=ether_types.ETH_TYPE_IP,
            eth_src=src_mac,
            eth_dst=dst_mac
        )

        actions = [
            parser.OFPActionOutput(out_port)
        ]

        instructions = [
            parser.OFPInstructionActions(
                ofp.OFPIT_APPLY_ACTIONS,
                actions
            )
        ]

        dp.send_msg(
            parser.OFPFlowMod(
                datapath=dp,
                cookie=self.ROUTE_COOKIE,
                priority=self.ROUTE_PRIORITY,
                match=match,
                instructions=instructions,
                command=ofp.OFPFC_ADD,
                idle_timeout=0,
                hard_timeout=0
            )
        )

    def delete_path_flow(
        self, dpid, src_mac, dst_mac
    ):
        dp = self.datapaths.get(dpid)

        if dp is None:
            return

        parser = dp.ofproto_parser
        ofp = dp.ofproto

        match = parser.OFPMatch(
            eth_type=ether_types.ETH_TYPE_IP,
            eth_src=src_mac,
            eth_dst=dst_mac
        )

        dp.send_msg(
            parser.OFPFlowMod(
                datapath=dp,
                cookie=self.ROUTE_COOKIE,
                cookie_mask=0xffffffffffffffff,
                table_id=0,
                command=ofp.OFPFC_DELETE_STRICT,
                priority=self.ROUTE_PRIORITY,
                out_port=ofp.OFPP_ANY,
                out_group=ofp.OFPG_ANY,
                match=match
            )
        )

    def program_path(
        self, src_mac, dst_mac, new_path
    ):
        dst = self.hosts.get(dst_mac)

        if dst is None or not new_path:
            return False

        old_path = self.active_paths.get(
            (src_mac, dst_mac), []
        )

        rules = []

        # Validate every switch and output port
        # before sending flow modifications.
        for index, dpid in enumerate(new_path):
            dp = self.datapaths.get(dpid)

            if dp is None:
                return False

            if index == len(new_path) - 1:
                out_port = dst["port"]
            else:
                out_port = self.network.get_port(
                    dpid, new_path[index + 1]
                )

            if out_port is None:
                return False

            rules.append(
                (dp, out_port)
            )

        # Downstream switches first.
        for dp, out_port in reversed(rules):
            self.add_flow(
                dp, src_mac, dst_mac, out_port
            )

        # Remove stale rules on switches which
        # are no longer part of the chosen route.
        obsolete = (
            set(old_path) - set(new_path)
        )

        for dpid in obsolete:
            self.delete_path_flow(
                dpid, src_mac, dst_mac
            )

        self.active_paths[
            (src_mac, dst_mac)
        ] = list(new_path)

        return True

    def install_path(self, src_mac, dst_mac):
        """
        Called from DynamicRouting Packet-In.
        Reuse an existing valid route instead
        of rewriting its OpenFlow rules.
        """
        key = (src_mac, dst_mac)

        paths = self.available_paths(
            src_mac, dst_mac
        )

        if not paths:
            return None

        current = self.active_paths.get(key)

        if current in paths:
            return current

        initial = paths[0]

        if self.program_path(
            src_mac, dst_mac, initial
        ):
            return initial

        return None

    def clear_routes(self):
        super(
            EnergyAwareRouting, self
        ).clear_routes()

        self.active_paths.clear()
        self.high_count.clear()
        self.low_count.clear()
        self.rerouted_in_episode.clear()
        self.last_route_change.clear()

    # =====================================
    # 4. Traffic monitoring
    # =====================================

    def reset_monitor_state(self):
        self.previous_stats.clear()
        self.port_load.clear()

        self.threshold = TrafficThreshold(
            capacity_mbps=self.CAPACITY_MBPS,
            window_size=3
        )

    def monitor_loop(self):
        while True:
            # Parent controller can invalidate
            # routes on real topology changes.
            current = self.topology_signature

            if current != self.last_topology_signature:
                self.reset_monitor_state()

                self.last_topology_signature = (
                    current
                )

                self.logger.info(
                    "Monitoring reset: topology changed"
                )

            for dp in list(
                self.datapaths.values()
            ):
                parser = dp.ofproto_parser
                ofp = dp.ofproto

                dp.send_msg(
                    parser.OFPPortStatsRequest(
                        dp, 0, ofp.OFPP_ANY
                    )
                )

            hub.sleep(self.MONITOR_INTERVAL)

    @set_ev_cls(
        ofp_event.EventOFPPortStatsReply,
        MAIN_DISPATCHER
    )
    def port_stats_handler(self, ev):
        dp = ev.msg.datapath
        dpid = dp.id
        now = time.time()

        rows = []

        for stat in ev.msg.body:
            port = stat.port_no

            if port >= 0xffffff00:
                continue

            key = (dpid, port)
            old = self.previous_stats.get(key)

            self.previous_stats[key] = (
                now,
                stat.rx_bytes,
                stat.tx_bytes
            )

            if old is None:
                continue

            dt = now - old[0]
            drx = stat.rx_bytes - old[1]
            dtx = stat.tx_bytes - old[2]

            if (
                dt <= 0
                or drx < 0
                or dtx < 0
            ):
                self.port_load.pop(key, None)
                continue

            rx_mbps = (
                drx * 8.0 / dt / 1000000.0
            )
            tx_mbps = (
                dtx * 8.0 / dt / 1000000.0
            )

            result = self.threshold.update(
                "s{}".format(dpid),
                port,
                rx_mbps,
                tx_mbps
            )

            utilization = result["utilization"]

            self.port_load[key] = utilization

            rows.append([
                time.strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
                "s{}".format(dpid),
                port,
                round(rx_mbps, 4),
                round(tx_mbps, 4),
                round(utilization * 100, 2),
                result["state"]
            ])

        if rows:
            with open(
                self.stats_csv, "a", newline=""
            ) as f:
                csv.writer(f).writerows(rows)

        if (
            time.monotonic()
            - self.last_evaluation
            >= self.MONITOR_INTERVAL
        ):
            self.last_evaluation = (
                time.monotonic()
            )
            self.evaluate_routes()

    # =====================================
    # 5. Anti-oscillation routing
    # =====================================

    def find_alternative(
        self, current_path,
        possible_paths, current_load
    ):
        candidates = []

        for path in possible_paths:
            if path == current_path:
                continue

            predicted = (
                self.predict_candidate_load(
                    current_path,
                    path,
                    current_load
                )
            )

            if predicted is None:
                continue

            if predicted > self.MAX_PREDICTED_LOAD:
                continue

            candidates.append((
                predicted,
                len(path),
                path
            ))

        if not candidates:
            return None

        return min(candidates)[2]

    def evaluate_routes(self):
        now = time.monotonic()

        # At most one route change per
        # controller decision cycle.
        for key, current_path in list(
            self.active_paths.items()
        ):
            src_mac, dst_mac = key

            possible_paths = self.available_paths(
                src_mac, dst_mac
            )

            if current_path not in possible_paths:
                continue

            load = self.path_load(current_path)

            if load is None:
                continue

            if load >= self.HIGH_THRESHOLD:
                self.high_count[key] += 1
                self.low_count[key] = 0

            elif load < self.LOW_THRESHOLD:
                self.low_count[key] += 1
                self.high_count[key] = 0

                if self.low_count[key] >= self.LOW_SAMPLES:
                    self.rerouted_in_episode.discard(key)

            else:
                self.high_count[key] = 0
                self.low_count[key] = 0

            elapsed = (
                now
                - self.last_route_change.get(
                    key, float("-inf")
                )
            )

            if elapsed < self.MIN_DWELL_TIME:
                continue

            # HIGH: one reroute per episode.
            if (
                self.high_count[key] >= self.HIGH_SAMPLES
                and key not in self.rerouted_in_episode
            ):
                alternative = self.find_alternative(
                    current_path,
                    possible_paths,
                    load
                )

                if alternative is not None:
                    if self.switch_route(
                        key,
                        current_path,
                        alternative,
                        "HIGH_REROUTE",
                        load
                    ):
                        self.rerouted_in_episode.add(
                            key
                        )
                        break

            # LOW: return to baseline only after
            # sustained low load and dwell time.
            elif (
                self.low_count[key] >= self.LOW_SAMPLES
            ):
                baseline = possible_paths[0]

                if baseline == current_path:
                    continue

                baseline_load = self.path_load(
                    baseline
                )

                if (
                    baseline_load is not None
                    and baseline_load < 0.20
                ):
                    if self.switch_route(
                        key,
                        current_path,
                        baseline,
                        "LOW_CONSOLIDATION",
                        load
                    ):
                        break

    # =====================================
    # 6. Reroute and event logging
    # =====================================

    def switch_route(
        self, key, old_path,
        new_path, reason, load
    ):
        src_mac, dst_mac = key

        if not self.program_path(
            src_mac, dst_mac, new_path
        ):
            return False

        self.last_route_change[key] = (
            time.monotonic()
        )

        self.high_count[key] = 0
        self.low_count[key] = 0

        old_text = "-".join(
            map(str, old_path)
        )
        new_text = "-".join(
            map(str, new_path)
        )

        self.logger.warning(
            "ROUTE CHANGE: %s -> %s | %s | "
            "%s -> %s | load=%.2f%%",
            src_mac,
            dst_mac,
            reason,
            old_text,
            new_text,
            load * 100
        )

        with open(
            self.events_csv,
            "a",
            newline=""
        ) as f:
            csv.writer(f).writerow([
                time.strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
                src_mac,
                dst_mac,
                old_text,
                new_text,
                reason,
                round(load * 100, 2)
            ])

        return True
