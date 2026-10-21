
# controller/dynamic_routing.py
# Topology-agnostic SDN Routing - OpenFlow 1.3

import time

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import (
    CONFIG_DISPATCHER, MAIN_DISPATCHER,
    DEAD_DISPATCHER, set_ev_cls
)
from ryu.ofproto import ofproto_v1_3
from ryu.lib import hub
from ryu.lib.packet import (
    packet, ethernet, arp, ipv4, ether_types
)
from ryu.topology import event
from ryu.topology.api import get_switch, get_link

from controller.network_graph import NetworkGraph


class DynamicRouting(app_manager.RyuApp):

    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]
    ROUTE_COOKIE = 0x53444E
    ROUTE_PRIORITY = 100

    def __init__(self, *args, **kwargs):
        super(DynamicRouting, self).__init__(
            *args, **kwargs
        )

        self.network = NetworkGraph()
        self.datapaths = {}
        self.hosts = {}
        self.access_ports = set()
        self.link_ports = set()
        self.topology_signature = None

        self.thread = hub.spawn(self.discovery_loop)

        self.logger.info(
            "Dynamic Routing Controller started"
        )

    # ====================================
    # 1. OpenFlow initialization
    # ====================================

    @set_ev_cls(
        ofp_event.EventOFPSwitchFeatures,
        CONFIG_DISPATCHER
    )
    def switch_features(self, ev):
        dp = ev.msg.datapath
        ofp = dp.ofproto
        parser = dp.ofproto_parser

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
    def switch_state(self, ev):
        dp = ev.datapath

        if ev.state == MAIN_DISPATCHER:
            self.datapaths[dp.id] = dp

        elif ev.state == DEAD_DISPATCHER:
            self.datapaths.pop(dp.id, None)
            self.remove_hosts_on_switch(dp.id)
            self.topology_signature = None

    # ====================================
    # 2. Topology discovery
    # ====================================

    @set_ev_cls(event.EventSwitchEnter)
    @set_ev_cls(event.EventSwitchLeave)
    @set_ev_cls(event.EventLinkAdd)
    @set_ev_cls(event.EventLinkDelete)
    def topology_event(self, ev):
        self.refresh_topology()

    def discovery_loop(self):
        while True:
            self.refresh_topology()
            hub.sleep(3)

    def refresh_topology(self):
        switches = get_switch(self, None)
        links = get_link(self, None)

        dpids = sorted(
            sw.dp.id for sw in switches
        )

        edges = sorted(
            (
                link.src.dpid,
                link.dst.dpid,
                link.src.port_no,
                link.dst.port_no
            )
            for link in links
        )

        signature = (tuple(dpids), tuple(edges))

        if signature == self.topology_signature:
            return

        self.network.update_topology(dpids, edges)

        self.link_ports = set()
        for src, dst, src_port, dst_port in edges:
            self.link_ports.add((src, src_port))
            self.link_ports.add((dst, dst_port))

        all_ports = set()

        for sw in switches:
            for port in sw.ports:
                if port.port_no < 0xffffff00:
                    all_ports.add(
                        (sw.dp.id, port.port_no)
                    )

        self.access_ports = (
            all_ports - self.link_ports
        )

        # Remove hosts on ports now identified as links
        changed = False

        for mac, host in list(self.hosts.items()):
            attachment = (
                host["switch"], host["port"]
            )

            if attachment not in self.access_ports:
                del self.hosts[mac]
                changed = True

        # Invalidate forwarding rules after topology change
        if self.topology_signature is not None:
            self.clear_routes()

        self.topology_signature = signature

        self.logger.info(
            "TOPOLOGY: %d switches, %d directed links",
            len(dpids), len(edges)
        )

        if changed:
            self.logger.info(
                "Host table updated after topology change"
            )

    # ====================================
    # 3. Host discovery
    # ====================================

    def remove_hosts_on_switch(self, dpid):
        for mac, host in list(self.hosts.items()):
            if host["switch"] == dpid:
                del self.hosts[mac]

    def learn_host(self, mac, ip, dpid, port):
        mac = mac.lower()
        attachment = (dpid, port)

        # Only learn from host-facing ports
        if attachment not in self.access_ports:
            return False

        if not ip or ip == "0.0.0.0":
            return False

        previous = self.hosts.get(mac)

        self.hosts[mac] = {
            "ip": ip,
            "switch": dpid,
            "port": port,
            "last_seen": time.time()
        }

        changed = (
            previous is None
            or previous["ip"] != ip
            or previous["switch"] != dpid
            or previous["port"] != port
        )

        if changed:
            self.logger.info(
                "HOST: %s IP=%s attached to s%s port=%s",
                mac, ip, dpid, port
            )

            if previous is not None:
                self.clear_routes()

        return True

    # ====================================
    # 4. Flow installation
    # ====================================

    def clear_routes(self):
        for dp in list(self.datapaths.values()):
            ofp = dp.ofproto
            parser = dp.ofproto_parser

            dp.send_msg(
                parser.OFPFlowMod(
                    datapath=dp,
                    cookie=self.ROUTE_COOKIE,
                    cookie_mask=0xffffffffffffffff,
                    table_id=0,
                    command=ofp.OFPFC_DELETE,
                    out_port=ofp.OFPP_ANY,
                    out_group=ofp.OFPG_ANY,
                    match=parser.OFPMatch()
                )
            )

    def add_flow(self, dp, src_mac, dst_mac, out_port):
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
                idle_timeout=30
            )
        )

    def install_path(self, src_mac, dst_mac):
        src = self.hosts.get(src_mac)
        dst = self.hosts.get(dst_mac)

        if src is None or dst is None:
            return None

        path = self.network.shortest_path(
            src["switch"], dst["switch"]
        )

        if not path:
            return None

        if any(dpid not in self.datapaths for dpid in path):
            return None

        # Install destination-to-source so downstream
        # switches receive rules before ingress.
        for index in range(len(path) - 1, -1, -1):
            dpid = path[index]
            dp = self.datapaths[dpid]

            if index == len(path) - 1:
                out_port = dst["port"]
            else:
                out_port = self.network.get_port(
                    dpid, path[index + 1]
                )

            if out_port is None:
                return None

            self.add_flow(
                dp, src_mac, dst_mac, out_port
            )

        return path

    # ====================================
    # 5. PacketOut helpers
    # ====================================

    def send_packet(self, dpid, out_port, data):
        dp = self.datapaths.get(dpid)

        if dp is None:
            return

        parser = dp.ofproto_parser
        ofp = dp.ofproto

        dp.send_msg(
            parser.OFPPacketOut(
                datapath=dp,
                buffer_id=ofp.OFP_NO_BUFFER,
                in_port=ofp.OFPP_CONTROLLER,
                actions=[
                    parser.OFPActionOutput(out_port)
                ],
                data=data
            )
        )

    def send_arp_to_access_ports(
        self, data, excluded=None, target=None
    ):
        # PacketOut directly to host-facing ports,
        # never across inter-switch links.
        if target is not None:
            host = self.hosts.get(target)

            if host is not None:
                key = (host["switch"], host["port"])

                if key in self.access_ports and key != excluded:
                    self.send_packet(
                        host["switch"], host["port"], data
                    )
                    return

        for dpid, port in sorted(self.access_ports):
            if (dpid, port) == excluded:
                continue

            self.send_packet(dpid, port, data)

    # ====================================
    # 6. Packet-In processing
    # ====================================

    @set_ev_cls(
        ofp_event.EventOFPPacketIn,
        MAIN_DISPATCHER
    )
    def packet_in(self, ev):
        msg = ev.msg
        dp = msg.datapath
        dpid = dp.id
        in_port = msg.match.get("in_port")

        if in_port is None:
            return

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)

        if eth is None:
            return

        if eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return

        # Do not forward traffic from inter-switch
        # ports through the controller.
        if (dpid, in_port) not in self.access_ports:
            return

        src_mac = eth.src.lower()
        dst_mac = eth.dst.lower()

        arp_pkt = pkt.get_protocol(arp.arp)

        if arp_pkt is not None:
            if arp_pkt.src_mac.lower() != src_mac:
                return

            self.learn_host(
                src_mac,
                arp_pkt.src_ip,
                dpid,
                in_port
            )

            target = None

            for mac, host in self.hosts.items():
                if host["ip"] == arp_pkt.dst_ip:
                    target = mac
                    break

            # ARP broadcast or known unicast:
            # deliver only to host-facing ports.
            self.send_arp_to_access_ports(
                msg.data,
                excluded=(dpid, in_port),
                target=target
            )
            return

        ip_pkt = pkt.get_protocol(ipv4.ipv4)

        if ip_pkt is None:
            return

        self.learn_host(
            src_mac, ip_pkt.src, dpid, in_port
        )

        if dst_mac not in self.hosts:
            return

        path = self.install_path(src_mac, dst_mac)

        if path is None:
            return

        # Also prepare reverse direction
        self.install_path(dst_mac, src_mac)

        if len(path) == 1:
            out_port = self.hosts[dst_mac]["port"]
        else:
            out_port = self.network.get_port(
                dpid, path[1]
            )

        if out_port is not None:
            self.send_packet(dpid, out_port, msg.data)

        self.logger.info(
            "ROUTE %s -> %s: %s",
            src_mac, dst_mac,
            " -> ".join(
                "s{}".format(node) for node in path
            )
        )
