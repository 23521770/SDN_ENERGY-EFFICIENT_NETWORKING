
# traffic_monitor.py
# Ryu OpenFlow 1.3 Port Statistics Monitor

import os
import csv
import time
import logging

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import (
    MAIN_DISPATCHER,
    DEAD_DISPATCHER,
    set_ev_cls
)
from ryu.ofproto import ofproto_v1_3
from ryu.lib import hub


class TrafficMonitor(app_manager.RyuApp):

    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(TrafficMonitor, self).__init__(
            *args, **kwargs
        )

        self.datapaths = {}
        self.previous_stats = {}
        self.monitor_interval = 5

        # Run ryu-manager from project root
        self.output_file = os.path.join(
            os.getcwd(),
            "results",
            "traffic_stats.csv"
        )

        os.makedirs(
            os.path.dirname(self.output_file),
            exist_ok=True
        )

        with open(self.output_file, "w") as f:
            writer = csv.writer(f)
            writer.writerow([
                "timestamp",
                "switch",
                "port",
                "rx_bytes",
                "tx_bytes",
                "rx_mbps",
                "tx_mbps",
                "total_mbps"
            ])

        self.monitor_thread = hub.spawn(
            self.monitor
        )

        self.logger.info(
            "Traffic Monitoring started"
        )

    @set_ev_cls(
        ofp_event.EventOFPStateChange,
        [MAIN_DISPATCHER, DEAD_DISPATCHER]
    )
    def state_change_handler(self, ev):

        datapath = ev.datapath
        dpid = datapath.id

        if ev.state == MAIN_DISPATCHER:
            if dpid not in self.datapaths:
                self.datapaths[dpid] = datapath
                self.logger.info(
                    "Switch s%s connected", dpid
                )

        elif ev.state == DEAD_DISPATCHER:
            self.datapaths.pop(dpid, None)

            for key in list(self.previous_stats):
                if key[0] == dpid:
                    del self.previous_stats[key]

            self.logger.info(
                "Switch s%s disconnected", dpid
            )

    def monitor(self):

        while True:
            for datapath in list(
                self.datapaths.values()
            ):
                self.request_stats(datapath)

            hub.sleep(self.monitor_interval)

    def request_stats(self, datapath):

        parser = datapath.ofproto_parser
        ofproto = datapath.ofproto

        request = parser.OFPPortStatsRequest(
            datapath,
            0,
            ofproto.OFPP_ANY
        )

        datapath.send_msg(request)

    @set_ev_cls(
        ofp_event.EventOFPPortStatsReply,
        MAIN_DISPATCHER
    )
    def port_stats_reply_handler(self, ev):

        datapath = ev.msg.datapath
        dpid = datapath.id

        timestamp = time.time()
        timestamp_text = time.strftime(
            "%Y-%m-%d %H:%M:%S",
            time.localtime(timestamp)
        )

        records = []

        for stat in sorted(
            ev.msg.body,
            key=lambda x: x.port_no
        ):

            port = stat.port_no

            # Skip reserved OpenFlow ports
            if port >= 0xffffff00:
                continue

            key = (dpid, port)

            rx_bytes = stat.rx_bytes
            tx_bytes = stat.tx_bytes

            rx_mbps = 0.0
            tx_mbps = 0.0

            if key in self.previous_stats:

                previous = self.previous_stats[key]

                interval = (
                    timestamp - previous["timestamp"]
                )

                delta_rx = (
                    rx_bytes - previous["rx_bytes"]
                )

                delta_tx = (
                    tx_bytes - previous["tx_bytes"]
                )

                if (
                    interval > 0
                    and delta_rx >= 0
                    and delta_tx >= 0
                ):
                    rx_mbps = (
                        delta_rx * 8 /
                        interval / 1000000
                    )

                    tx_mbps = (
                        delta_tx * 8 /
                        interval / 1000000
                    )

            self.previous_stats[key] = {
                "timestamp": timestamp,
                "rx_bytes": rx_bytes,
                "tx_bytes": tx_bytes
            }

            total_mbps = rx_mbps + tx_mbps

            records.append([
                timestamp_text,
                "s{}".format(dpid),
                port,
                rx_bytes,
                tx_bytes,
                round(rx_mbps, 4),
                round(tx_mbps, 4),
                round(total_mbps, 4)
            ])

            self.logger.info(
                "s%s port=%s RX=%.3f Mbps "
                "TX=%.3f Mbps",
                dpid,
                port,
                rx_mbps,
                tx_mbps
            )

        if records:
            with open(
                self.output_file,
                "a"
            ) as f:
                writer = csv.writer(f)
                writer.writerows(records)
