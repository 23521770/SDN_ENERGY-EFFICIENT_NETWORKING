
# controller/topology_discovery.py
# Dynamic topology discovery using Ryu + LLDP

from ryu.base import app_manager
from ryu.controller.handler import MAIN_DISPATCHER
from ryu.controller.handler import set_ev_cls

from ryu.topology import event
from ryu.topology.api import get_switch, get_link

from controller.network_graph import NetworkGraph


class TopologyDiscovery(app_manager.RyuApp):

    def __init__(self, *args, **kwargs):
        super(TopologyDiscovery, self).__init__(
            *args, **kwargs
        )

        self.network = NetworkGraph()
        self.last_signature = None

        self.logger.info(
            "Dynamic Topology Discovery started"
        )

    @set_ev_cls(event.EventSwitchEnter)
    def switch_enter_handler(self, ev):
        self.refresh_topology()

    @set_ev_cls(event.EventSwitchLeave)
    def switch_leave_handler(self, ev):
        self.refresh_topology()

    @set_ev_cls(event.EventLinkAdd)
    def link_add_handler(self, ev):
        self.refresh_topology()

    @set_ev_cls(event.EventLinkDelete)
    def link_delete_handler(self, ev):
        self.refresh_topology()

    def refresh_topology(self):
        # Fetch live topology from Ryu
        switch_objects = get_switch(self, None)
        link_objects = get_link(self, None)

        switches = [
            sw.dp.id
            for sw in switch_objects
        ]

        links = []

        for link in link_objects:
            links.append((
                link.src.dpid,
                link.dst.dpid,
                link.src.port_no,
                link.dst.port_no
            ))

        signature = (
            tuple(sorted(switches)),
            tuple(sorted(links))
        )

        if signature == self.last_signature:
            return

        self.network.update_topology(
            switches, links
        )

        self.last_signature = signature

        self.logger.info(
            "========== TOPOLOGY UPDATE =========="
        )

        summary = self.network.summary()

        self.logger.info(
            "Switch count: %s",
            summary["switches"]
        )

        self.logger.info(
            "Directed link count: %s",
            summary["directed_links"]
        )

        self.logger.info(
            "Connected (weak): %s",
            summary["weakly_connected"]
        )

        self.logger.info(
            "Switches: %s",
            self.network.get_switches()
        )

        for src, dst, attrs in self.network.get_links():
            self.logger.info(
                "LINK: s%s(port %s) -> s%s(port %s)",
                src,
                attrs["src_port"],
                dst,
                attrs["dst_port"]
            )

        self.show_sample_paths()

        self.logger.info(
            "====================================="
        )

    def show_sample_paths(self):
        switches = self.network.get_switches()

        if len(switches) < 2:
            return

        src = switches[0]
        dst = switches[-1]

        paths = self.network.k_shortest_paths(
            src, dst, k=3
        )

        if not paths:
            self.logger.info(
                "No path from s%s to s%s",
                src, dst
            )
            return

        for index, path in enumerate(paths, 1):
            self.logger.info(
                "PATH %s: %s",
                index,
                " -> ".join(
                    "s{}".format(node)
                    for node in path
                )
            )
