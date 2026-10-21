
# controller/host_discovery.py
# Dynamic host discovery for Ryu OpenFlow 1.3

import csv
import os
import time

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
from ryu.lib.packet import (
    packet, ethernet, arp, ipv4, ether_types
)
from ryu.topology.api import get_link


class HostDiscovery(app_manager.RyuApp):

    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(HostDiscovery, self).__init__(
            *args, **kwargs
        )

        self.datapaths = {}
        self.hosts = {}
        self.access_ports = set()
        self.inter_switch_ports = set()

        self.csv_path = os.path.join(
            os.getcwd(), "results", "hosts.csv"
        )

        os.makedirs(
            os.path.dirname(self.csv_path),
            exist_ok=True
        )

        self.logger.info(
            "Host Discovery started"
        )

        self.refresh_thread = hub.spawn(
            self.refresh_loop
        )

    @set_ev_cls(
        ofp_event.EventOFPSwitchFeatures,
        CONFIG_DISPATCHER
    )
    def switch_features_handler(self, ev):
        dp = ev.msg.datapath
        parser = dp.ofproto_parser
        ofp = dp.ofproto

        # Send ARP packets to controller
        match = parser.OFPMatch(
            eth_type=ether_types.ETH_TYPE_ARP
        )

        actions = [
            parser.OFPActionOutput(
                ofp.OFPP_CONTROLLER,
                ofp.OFPCML_NO_BUFFER
            )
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
                priority=100,
                match=match,
                instructions=instructions
            )
        )

    @set_ev_cls(
        ofp_event.EventOFPStateChange,
        [MAIN_DISPATCHER, DEAD_DISPATCHER]
    )
    def state_change_handler(self, ev):
        dp = ev.datapath
        dpid = dp.id

        if ev.state == MAIN_DISPATCHER:
            self.datapaths[dpid] = dp

        elif ev.state == DEAD_DISPATCHER:
            self.datapaths.pop(dpid, None)

            for mac in list(self.hosts):
                if self.hosts[mac]["switch"] == dpid:
                    del self.hosts[mac]

            self.save_hosts()

    def refresh_loop(self):
        while True:
            self.refresh_inter_switch_ports()
            hub.sleep(3)

    def refresh_inter_switch_ports(self):
        try:
            links = get_link(self, None)
        except Exception as exc:
            self.logger.warning(
                "Topology not ready: %s", exc
            )
            return

        ports = set()

        for link in links:
            ports.add((
                link.src.dpid,
                link.src.port_no
            ))
            ports.add((
                link.dst.dpid,
                link.dst.port_no
            ))

        self.inter_switch_ports = ports

        self.access_ports = set()

        for dpid, dp in self.datapaths.items():
            for port_no in dp.ports:
                # dp.ports can be a dictionary
                if port_no >= 0xffffff00:
                    continue

                if (dpid, port_no) not in ports:
                    self.access_ports.add(
                        (dpid, port_no)
                    )

        # Remove entries now known to be on links
        changed = False

        for mac in list(self.hosts):
            host = self.hosts[mac]

            key = (
                host["switch"],
                host["port"]
            )

            if key in ports:
                del self.hosts[mac]
                changed = True

        if changed:
            self.save_hosts()

    @set_ev_cls(
        ofp_event.EventOFPPacketIn,
        MAIN_DISPATCHER
    )
    def packet_in_handler(self, ev):
        msg = ev.msg
        dp = msg.datapath
        dpid = dp.id

        in_port = msg.match.get("in_port")

        if in_port is None:
            return

        key = (dpid, in_port)

        # Never learn hosts on discovered links
        if key in self.inter_switch_ports:
            return

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)

        if eth is None:
            return

        if eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return

        src_mac = eth.src.lower()

        if src_mac.startswith("01:"):
            return

        arp_pkt = pkt.get_protocol(arp.arp)
        ip_pkt = pkt.get_protocol(ipv4.ipv4)

        ip_address = None

        if arp_pkt:
            # Ignore gratuitous/unspecified IP
            if arp_pkt.src_ip != "0.0.0.0":
                ip_address = arp_pkt.src_ip

        elif ip_pkt:
            ip_address = ip_pkt.src

        if ip_address is None:
            return

        previous = self.hosts.get(src_mac)

        current = {
            "mac": src_mac,
            "ip": ip_address,
            "switch": dpid,
            "port": in_port,
            "last_seen": time.time()
        }

        self.hosts[src_mac] = current

        if (
            previous is None
            or previous["ip"] != ip_address
            or previous["switch"] != dpid
            or previous["port"] != in_port
        ):
            self.logger.info(
                "HOST DISCOVERED: %s IP=%s "
                "s%s port=%s",
                src_mac,
                ip_address,
                dpid,
                in_port
            )

            self.save_hosts()

    def save_hosts(self):
        with open(
            self.csv_path, "w", newline=""
        ) as f:
            writer = csv.writer(f)

            writer.writerow([
                "mac", "ip",
                "switch", "port",
                "last_seen"
            ])

            for mac in sorted(self.hosts):
                h = self.hosts[mac]

                writer.writerow([
                    mac,
                    h["ip"],
                    "s{}".format(h["switch"]),
                    h["port"],
                    time.strftime(
                        "%Y-%m-%d %H:%M:%S",
                        time.localtime(
                            h["last_seen"]
                        )
                    )
                ])
