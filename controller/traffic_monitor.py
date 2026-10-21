
# controller/traffic_monitor.py

import os
import csv
import time

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import (
    MAIN_DISPATCHER,
    DEAD_DISPATCHER,
    set_ev_cls
)
from ryu.ofproto import ofproto_v1_3
from ryu.lib import hub

from controller.traffic_threshold import TrafficThreshold


class TrafficMonitor(app_manager.RyuApp):

    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(TrafficMonitor, self).__init__(
            *args, **kwargs
        )

        self.datapaths = {}
        self.previous_stats = {}
        self.monitor_interval = 5

        self.threshold = TrafficThreshold(
            capacity_mbps=10.0,
            window_size=3
        )

        result_dir = os.path.join(
            os.getcwd(), "results"
        )
        os.makedirs(result_dir, exist_ok=True)

        self.stats_file = os.path.join(
            result_dir, "traffic_stats.csv"
        )

        self.threshold_file = os.path.join(
            result_dir, "traffic_threshold.csv"
        )

        self.initialize_csv(
            self.stats_file,
            [
                "timestamp", "switch", "port",
                "rx_bytes", "tx_bytes",
                "rx_mbps", "tx_mbps",
                "total_mbps"
            ]
        )

        self.initialize_csv(
            self.threshold_file,
            [
                "timestamp", "switch", "port",
                "traffic_mbps",
                "utilization_percent",
                "state", "changed"
            ]
        )

        self.monitor_thread = hub.spawn(
            self.monitor
        )

        self.logger.info(
            "Traffic Monitoring + Threshold started"
        )

    def initialize_csv(self, filename, header):
        with open(filename, "w", newline="") as f:
            csv.writer(f).writerow(header)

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

            self.threshold.remove_switch(
                "s{}".format(dpid)
            )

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
        switch = "s{}".format(dpid)

        now = time.time()
        timestamp = time.strftime(
            "%Y-%m-%d %H:%M:%S",
            time.localtime(now)
        )

        stats_rows = []
        threshold_rows = []

        for stat in sorted(
            ev.msg.body,
            key=lambda x: x.port_no
        ):
            port = stat.port_no

            # Skip OpenFlow reserved ports
            if port >= 0xffffff00:
                continue

            key = (dpid, port)
            rx_bytes = stat.rx_bytes
            tx_bytes = stat.tx_bytes

            previous = self.previous_stats.get(key)

            # Save latest counter sample
            self.previous_stats[key] = {
                "timestamp": now,
                "rx_bytes": rx_bytes,
                "tx_bytes": tx_bytes
            }

            # First sample cannot produce a rate
            if previous is None:
                continue

            interval = now - previous["timestamp"]
            delta_rx = rx_bytes - previous["rx_bytes"]
            delta_tx = tx_bytes - previous["tx_bytes"]

            # Ignore reset counters or invalid time
            if (
                interval <= 0
                or delta_rx < 0
                or delta_tx < 0
            ):
                continue

            rx_mbps = (
                delta_rx * 8.0 /
                interval / 1000000.0
            )

            tx_mbps = (
                delta_tx * 8.0 /
                interval / 1000000.0
            )

            total_mbps = rx_mbps + tx_mbps

            stats_rows.append([
                timestamp, switch, port,
                rx_bytes, tx_bytes,
                round(rx_mbps, 4),
                round(tx_mbps, 4),
                round(total_mbps, 4)
            ])

            # Classify traffic immediately
            result = self.threshold.update(
                switch=switch,
                port=port,
                rx_mbps=rx_mbps,
                tx_mbps=tx_mbps
            )

            threshold_rows.append([
                timestamp,
                switch,
                port,
                round(result["traffic_mbps"], 4),
                round(result["utilization"] * 100, 2),
                result["state"],
                result["changed"]
            ])

            self.logger.info(
                "%s port=%s RX=%.3f TX=%.3f "
                "Load=%.1f%% State=%s",
                switch, port,
                rx_mbps, tx_mbps,
                result["utilization"] * 100,
                result["state"]
            )

            if result["changed"]:
                self.logger.warning(
                    "TRAFFIC CHANGE: %s port=%s "
                    "%s -> %s",
                    switch, port,
                    result["previous_state"],
                    result["state"]
                )

        if stats_rows:
            with open(
                self.stats_file, "a", newline=""
            ) as f:
                csv.writer(f).writerows(stats_rows)

        if threshold_rows:
            with open(
                self.threshold_file, "a", newline=""
            ) as f:
                csv.writer(f).writerows(
                    threshold_rows
                )
