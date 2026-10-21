
# controller/energy_routing.py
# SDN Energy-Aware Routing - Diamond Topology
# Python 3 + Ryu + OpenFlow 1.3

import os
import csv
import time
from collections import deque

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import (
    CONFIG_DISPATCHER,
    MAIN_DISPATCHER,
    DEAD_DISPATCHER,
    set_ev_cls
)
from ryu.ofproto import ofproto_v1_3
from ryu.lib import hub
from ryu.lib.packet import packet, ethernet, arp, ether_types

from controller.traffic_threshold import TrafficThreshold


class EnergyRouting(app_manager.RyuApp):

    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    # Topology port numbering from topology.py
    # Port 1 on every switch connects to its host
    PORTS = {
        1: {2: 2, 3: 3},
        2: {1: 2, 4: 3},
        3: {1: 2, 4: 3},
        4: {2: 2, 3: 3}
    }

    HOSTS = {
        1: ("10.0.0.1", "00:00:00:00:00:01"),
        2: ("10.0.0.2", "00:00:00:00:00:02"),
        3: ("10.0.0.3", "00:00:00:00:00:03"),
        4: ("10.0.0.4", "00:00:00:00:00:04")
    }

    PATH_A = [1, 2, 4]
    PATH_B = [1, 3, 4]

    # Fixed spanning tree for all other host pairs
    TREE = {
        1: [2],
        2: [1, 4],
        3: [4],
        4: [2, 3]
    }

    def __init__(self, *args, **kwargs):
        super(EnergyRouting, self).__init__(
            *args, **kwargs
        )

        self.datapaths = {}
        self.previous_stats = {}
        self.threshold = TrafficThreshold(
            capacity_mbps=10.0,
            window_size=3
        )

        self.active_path = "A"
        self.rules_ready = False
        self.last_switch_time = time.monotonic()
        self.cooldown = 20
        self.monitor_interval = 5

        result_dir = os.path.join(
            os.getcwd(), "results"
        )
        os.makedirs(result_dir, exist_ok=True)

        self.event_file = os.path.join(
            result_dir, "routing_events.csv"
        )

        with open(
            self.event_file, "w", newline=""
        ) as f:
            csv.writer(f).writerow([
                "timestamp",
                "old_path",
                "new_path",
                "state",
                "utilization_percent"
            ])

        self.monitor_thread = hub.spawn(
            self.monitor
        )

        self.logger.info(
            "Energy Routing Controller started"
        )

    def host_mac(self, host_id):
        return self.HOSTS[host_id][1]

    def tree_path(self, source, destination):
        queue = deque([[source]])
        visited = set()

        while queue:
            path = queue.popleft()
            current = path[-1]

            if current == destination:
                return path

            if current in visited:
                continue

            visited.add(current)

            for neighbor in self.TREE[current]:
                if neighbor not in visited:
                    queue.append(path + [neighbor])

        raise RuntimeError("No path available")

    def get_path(self, source, destination):
        if source == 1 and destination == 4:
            path = (
                self.PATH_A if self.active_path == "A"
                else self.PATH_B
            )
            return path[:]

        if source == 4 and destination == 1:
            path = (
                self.PATH_A if self.active_path == "A"
                else self.PATH_B
            )
            return list(reversed(path))

        return self.tree_path(source, destination)

    def add_flow(self, dp, match, out_port):
        parser = dp.ofproto_parser
        ofp = dp.ofproto

        actions = [
            parser.OFPActionOutput(out_port)
        ]

        instructions = [
            parser.OFPInstructionActions(
                ofp.OFPIT_APPLY_ACTIONS,
                actions
            )
        ]

        mod = parser.OFPFlowMod(
            datapath=dp,
            priority=100,
            match=match,
            instructions=instructions
        )

        dp.send_msg(mod)

    def delete_pair(self, dp, source, destination):
        parser = dp.ofproto_parser
        ofp = dp.ofproto

        match = parser.OFPMatch(
            eth_type=ether_types.ETH_TYPE_IP,
            eth_src=self.host_mac(source),
            eth_dst=self.host_mac(destination)
        )

        mod = parser.OFPFlowMod(
            datapath=dp,
            command=ofp.OFPFC_DELETE,
            out_port=ofp.OFPP_ANY,
            out_group=ofp.OFPG_ANY,
            match=match
        )

        dp.send_msg(mod)

    def install_pair(self, source, destination):
        path = self.get_path(source, destination)

        for index, switch_id in enumerate(path):
            dp = self.datapaths[switch_id]
            parser = dp.ofproto_parser

            if index == len(path) - 1:
                out_port = 1
            else:
                next_switch = path[index + 1]
                out_port = self.PORTS[
                    switch_id
                ][next_switch]

            match = parser.OFPMatch(
                eth_type=ether_types.ETH_TYPE_IP,
                eth_src=self.host_mac(source),
                eth_dst=self.host_mac(destination)
            )

            self.add_flow(dp, match, out_port)

    def install_all_routes(self):
        if len(self.datapaths) != 4:
            return

        # Remove old routing rules
        for dp in self.datapaths.values():
            for source in self.HOSTS:
                for destination in self.HOSTS:
                    if source != destination:
                        self.delete_pair(
                            dp, source, destination
                        )

        # Install deterministic unicast paths
        for source in self.HOSTS:
            for destination in self.HOSTS:
                if source != destination:
                    self.install_pair(
                        source, destination
                    )

        self.rules_ready = True
        self.logger.info(
            "All IPv4 routes installed. Path=%s",
            self.active_path
        )

    @set_ev_cls(
        ofp_event.EventOFPSwitchFeatures,
        CONFIG_DISPATCHER
    )
    def switch_features_handler(self, ev):
        dp = ev.msg.datapath
        parser = dp.ofproto_parser
        ofp = dp.ofproto

        # Table miss to controller for ARP
        match = parser.OFPMatch()

        actions = [
            parser.OFPActionOutput(
                ofp.OFPP_CONTROLLER,
                ofp.OFPCML_NO_BUFFER
            )
        ]

        inst = [
            parser.OFPInstructionActions(
                ofp.OFPIT_APPLY_ACTIONS,
                actions
            )
        ]

        dp.send_msg(
            parser.OFPFlowMod(
                datapath=dp,
                priority=0,
                match=match,
                instructions=inst
            )
        )

    @set_ev_cls(
        ofp_event.EventOFPStateChange,
        [MAIN_DISPATCHER, DEAD_DISPATCHER]
    )
    def state_handler(self, ev):
        dp = ev.datapath
        dpid = dp.id

        if ev.state == MAIN_DISPATCHER:
            if dpid in self.PORTS:
                self.datapaths[dpid] = dp
                self.logger.info(
                    "Switch s%s connected", dpid
                )

                if len(self.datapaths) == 4:
                    self.install_all_routes()

        elif ev.state == DEAD_DISPATCHER:
            self.datapaths.pop(dpid, None)
            self.rules_ready = False
            self.previous_stats.pop((dpid, 1), None)
            self.logger.warning(
                "Switch s%s disconnected", dpid
            )

    @set_ev_cls(
        ofp_event.EventOFPPacketIn,
        MAIN_DISPATCHER
    )
    def packet_in_handler(self, ev):
        msg = ev.msg
        dp = msg.datapath
        pkt = packet.Packet(msg.data)

        arp_packet = pkt.get_protocol(arp.arp)

        if arp_packet is None:
            return

        if arp_packet.opcode != arp.ARP_REQUEST:
            return

        requested_ip = arp_packet.dst_ip

        target_mac = None

        for host_ip, host_mac in self.HOSTS.values():
            if host_ip == requested_ip:
                target_mac = host_mac
                break

        if target_mac is None:
            return

        reply = packet.Packet()

        reply.add_protocol(
            ethernet.ethernet(
                dst=arp_packet.src_mac,
                src=target_mac,
                ethertype=ether_types.ETH_TYPE_ARP
            )
        )

        reply.add_protocol(
            arp.arp(
                opcode=arp.ARP_REPLY,
                src_mac=target_mac,
                src_ip=requested_ip,
                dst_mac=arp_packet.src_mac,
                dst_ip=arp_packet.src_ip
            )
        )

        reply.serialize()

        parser = dp.ofproto_parser
        ofp = dp.ofproto
        in_port = msg.match["in_port"]

        dp.send_msg(
            parser.OFPPacketOut(
                datapath=dp,
                buffer_id=ofp.OFP_NO_BUFFER,
                in_port=ofp.OFPP_CONTROLLER,
                actions=[
                    parser.OFPActionOutput(in_port)
                ],
                data=reply.data
            )
        )

    def monitor(self):
        while True:
            for dp in list(self.datapaths.values()):
                parser = dp.ofproto_parser
                ofp = dp.ofproto

                req = parser.OFPPortStatsRequest(
                    dp, 0, ofp.OFPP_ANY
                )

                dp.send_msg(req)

            hub.sleep(self.monitor_interval)

    @set_ev_cls(
        ofp_event.EventOFPPortStatsReply,
        MAIN_DISPATCHER
    )
    def stats_reply_handler(self, ev):
        dp = ev.msg.datapath

        # Observe h1 ingress traffic at s1 port 1
        if dp.id != 1 or not self.rules_ready:
            return

        now = time.time()

        for stat in ev.msg.body:
            if stat.port_no != 1:
                continue

            key = (1, 1)

            previous = self.previous_stats.get(key)

            self.previous_stats[key] = {
                "time": now,
                "bytes": stat.rx_bytes
            }

            if previous is None:
                continue

            dt = now - previous["time"]
            delta = (
                stat.rx_bytes - previous["bytes"]
            )

            if dt <= 0 or delta < 0:
                continue

            rx_mbps = delta * 8.0 / dt / 1000000.0

            result = self.threshold.update(
                "s1", 1, rx_mbps, 0
            )

            state = result["state"]
            utilization = result["utilization"] * 100

            self.logger.info(
                "Traffic %.3f Mbps | Load %.1f%% "
                "| State %s | Path %s",
                rx_mbps, utilization,
                state, self.active_path
            )

            if state == "HIGH":
                desired_path = "B"
            elif state == "LOW":
                desired_path = "A"
            else:
                desired_path = self.active_path

            if (
                desired_path != self.active_path
                and time.monotonic()
                - self.last_switch_time >= self.cooldown
            ):
                self.change_path(
                    desired_path, state, utilization
                )

    def change_path(
        self, new_path, state, utilization
    ):
        old_path = self.active_path
        self.active_path = new_path

        # Reconfigure both h1->h4 and h4->h1
        for dp in self.datapaths.values():
            self.delete_pair(dp, 1, 4)
            self.delete_pair(dp, 4, 1)

        self.install_pair(1, 4)
        self.install_pair(4, 1)

        self.last_switch_time = time.monotonic()

        self.logger.warning(
            "ROUTE CHANGE: Path %s -> %s | %s",
            old_path, new_path, state
        )

        with open(
            self.event_file, "a", newline=""
        ) as f:
            csv.writer(f).writerow([
                time.strftime("%Y-%m-%d %H:%M:%S"),
                old_path,
                new_path,
                state,
                round(utilization, 2)
            ])
