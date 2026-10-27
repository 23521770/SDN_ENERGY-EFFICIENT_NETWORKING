"""Ryu/OpenFlow 1.3 adapter for Technical Specification v1.0.

Run this app alone with --observe-links. All blocking request/reply work runs
in green workers; Ryu's event queue remains free to deliver replies.
"""
import csv
import json
import os
import time
from pathlib import Path
from ryu.controller import ofp_event
from ryu.controller.handler import MAIN_DISPATCHER, DEAD_DISPATCHER, set_ev_cls
from ryu.lib import hub
from controller import config as cfg
from controller.dynamic_routing import DynamicRouting
from controller.link_control import LinkControl, connected, edge, path_edges, simple_paths
from controller.metrics import CounterRates, EnergyMeter, link_power
from controller.routing_policy import plan, sleep_plan


class EnergyRouting(DynamicRouting):
    def __init__(self, *args, **kwargs):
        self.ready = False
        self.links = LinkControl()
        self.links.clock = time.monotonic
        self.routes = {}
        self.pending = {}
        self.errors = set()
        self.command_ids = set()
        self.port_desc = {}
        self.port_rates = CounterRates()
        self.flow_rates = CounterRates()
        self.low_samples = 0
        self.last_low_sample = None
        self.packet_workers = 0
        self.degraded = False
        self.mode = os.environ.get('SDN_MODE', 'energy')
        if self.mode not in ('baseline', 'energy'):
            raise ValueError('SDN_MODE must be baseline or energy')
        self.optimized = self.mode == 'energy' and cfg.ENABLE_ENERGY_ROUTING
        self.output = Path(os.environ.get('SDN_RESULTS_DIR', 'results/live'))
        self.output.mkdir(parents=True, exist_ok=True)
        self.event_history = []
        self.meter = EnergyMeter()
        self.lock = hub.Semaphore(1)
        self.session = str(time.time_ns())
        super(EnergyRouting, self).__init__(*args, **kwargs)
        self.worker = hub.spawn(self.control_loop)

    # Static physical inventory survives LLDP disappearance caused by sleeping.
    # Unexpected topologies are outside this MVP; only port 1 can learn hosts.
    def discovery_loop(self):
        while True:
            hub.sleep(3)

    def refresh_topology(self):
        if not hasattr(self, 'network'):
            return
        self.access_ports = {(s, 1) for s in cfg.SWITCH_IDS if s in self.datapaths}
        self.link_ports = {ep for link in self.links.links.values() for ep in link.endpoints}
        edges = []
        for a, b in self.links.active():
            if a in self.datapaths and b in self.datapaths:
                pa, pb = self.links.port(a, b), self.links.port(b, a)
                edges.extend([(a, b, pa, pb), (b, a, pb, pa)])
        self.network.update_topology(sorted(self.datapaths), edges)

    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER])
    def switch_state(self, ev):
        super(EnergyRouting, self).switch_state(ev)
        if ev.state == DEAD_DISPATCHER:
            self.ready = False
            for link in self.links.links.values():
                if ev.datapath.id in (link.a, link.b):
                    link.state = 'DOWN'
        self.refresh_topology()

    @set_ev_cls(ofp_event.EventOFPPortStatus, MAIN_DISPATCHER)
    def port_status(self, ev):
        # Poll descriptors before trusting status; immediately stop optimization
        # on unexpected loss, even if a migration worker is in flight.
        dp, port = ev.msg.datapath, ev.msg.desc
        self.port_desc[dp.id, port.port_no] = port
        down = bool(port.config & dp.ofproto.OFPPC_PORT_DOWN or
                    port.state & dp.ofproto.OFPPS_LINK_DOWN or
                    ev.msg.reason == dp.ofproto.OFPPR_DELETE)
        if down:
            for link in self.links.links.values():
                if (dp.id, port.port_no) in link.endpoints and link.state == 'ACTIVE':
                    link.state = 'DOWN'
                    self.low_samples = 0
                    self.refresh_topology()

    def request(self, dp, msg):
        dp.set_xid(msg)
        key = (dp.id, msg.xid)
        slot = dict(done=False, body=[], failed=False)
        self.pending[key] = slot
        dp.send_msg(msg)
        deadline = time.monotonic() + cfg.REPLY_TIMEOUT
        try:
            while not slot['done'] and not slot['failed'] and time.monotonic() < deadline:
                hub.sleep(0.01)
            if slot['failed'] or not slot['done']:
                raise RuntimeError('OpenFlow reply timeout/error: {}'.format(key))
            return slot['body']
        finally:
            self.pending.pop(key, None)

    @set_ev_cls(ofp_event.EventOFPBarrierReply, MAIN_DISPATCHER)
    @set_ev_cls(ofp_event.EventOFPPortDescStatsReply, MAIN_DISPATCHER)
    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    @set_ev_cls(ofp_event.EventOFPFlowStatsReply, MAIN_DISPATCHER)
    def reply(self, ev):
        msg = ev.msg
        slot = self.pending.get((msg.datapath.id, msg.xid))
        if slot is not None:
            slot['body'].extend(getattr(msg, 'body', []))
            slot['done'] = not (getattr(msg, 'flags', 0) & msg.datapath.ofproto.OFPMPF_REPLY_MORE)

    @set_ev_cls(ofp_event.EventOFPErrorMsg, MAIN_DISPATCHER)
    def error(self, ev):
        key = (ev.msg.datapath.id, ev.msg.xid)
        if key in self.command_ids:
            self.errors.add(key)
        if key in self.pending:
            self.pending[key]['failed'] = True
        self.logger.error('OpenFlow error xid=%s type=%s code=%s', key, ev.msg.type, ev.msg.code)

    def confirmed(self, dp, messages):
        keys = []
        try:
            for msg in messages:
                dp.set_xid(msg)
                key = (dp.id, msg.xid)
                keys.append(key)
                self.command_ids.add(key)
                dp.send_msg(msg)
            self.request(dp, dp.ofproto_parser.OFPBarrierRequest(dp))
            if any(key in self.errors for key in keys):
                raise RuntimeError('Switch rejected OpenFlow operation')
        finally:
            for key in keys:
                self.command_ids.discard(key)
                self.errors.discard(key)

    def descriptors(self):
        descriptions = {}
        for dpid, dp in list(self.datapaths.items()):
            for port in self.request(dp, dp.ofproto_parser.OFPPortDescStatsRequest(dp, 0)):
                descriptions[dpid, port.port_no] = port
        self.port_desc = descriptions

    def endpoint_up(self, endpoint):
        port = self.port_desc.get(endpoint)
        dp = self.datapaths.get(endpoint[0])
        return bool(port and dp and not (port.config & dp.ofproto.OFPPC_PORT_DOWN)
                    and not (port.state & dp.ofproto.OFPPS_LINK_DOWN))

    def apply_ports(self, link, target):
        try:
            # No host/controller port can enter this list.
            for dpid, port_no in link.endpoints:
                dp = self.datapaths[dpid]
                port = self.port_desc[dpid, port_no]
                self.confirmed(dp, [dp.ofproto_parser.OFPPortMod(
                    datapath=dp, port_no=port_no, hw_addr=port.hw_addr,
                    config=dp.ofproto.OFPPC_PORT_DOWN if target == 'SLEEP' else 0,
                    mask=dp.ofproto.OFPPC_PORT_DOWN, advertise=0)])
            deadline = time.monotonic() + cfg.REPLY_TIMEOUT
            while time.monotonic() < deadline:
                self.descriptors()
                if target == 'ACTIVE' and all(self.endpoint_up(ep) for ep in link.endpoints):
                    return True
                if target == 'SLEEP' and all(
                    self.port_desc[ep].config & self.datapaths[ep[0]].ofproto.OFPPC_PORT_DOWN
                    for ep in link.endpoints):
                    return True
                hub.sleep(0.1)
        except (KeyError, RuntimeError) as exc:
            self.logger.error('Port transition failed: %s', exc)
        return False

    def event(self, reason, **values):
        item = dict(timestamp=time.time(), reason=reason, **values)
        self.event_history.append(item)
        self.event_history = self.event_history[-50:]
        with (self.output / 'events.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(item) + '\n')

    def append_csv(self, name, fields, rows):
        file = self.output / name
        exists = file.exists()
        with file.open('a', newline='', encoding='utf-8') as stream:
            writer = csv.writer(stream)
            if not exists:
                writer.writerow(fields)
            writer.writerows(rows)

    def change_link(self, key, target, emergency=False):
        ok = self.links.transition(key, target, time.monotonic(), self.apply_ports,
                                   paths=self.routes.values(), emergency=emergency)
        self.refresh_topology()
        self.low_samples = 0
        for endpoint in self.links.links[key].endpoints:
            self.port_rates.previous.pop(endpoint, None)
        if ok and target == 'ACTIVE':
            # Establish fresh byte baselines after waking, before migrating.
            for dpid, port_no in self.links.links[key].endpoints:
                dp = self.datapaths[dpid]
                for stat in self.request(dp, dp.ofproto_parser.OFPPortStatsRequest(dp, 0, port_no)):
                    self.port_rates.update((dpid, port_no), time.monotonic(), stat.rx_bytes, stat.tx_bytes)
        if ok:
            self.event('SLEEP' if target == 'SLEEP' else 'WAKE', link=list(key), emergency=emergency)
        else:
            self.event('LINK_TRANSITION_FAILED', link=list(key), target=target)
        return ok

    def initialize_network(self):
        if set(self.datapaths) != set(cfg.SWITCH_IDS):
            return False
        self.descriptors()
        # Discard stale forwarding from a previous controller session, then
        # restore all known inter-switch ports before enabling optimization.
        for dp in self.datapaths.values():
            ofp, parser = dp.ofproto, dp.ofproto_parser
            self.confirmed(dp, [parser.OFPFlowMod(datapath=dp, cookie=self.ROUTE_COOKIE,
                cookie_mask=0xffffffffffffffff, table_id=0, command=ofp.OFPFC_DELETE,
                out_port=ofp.OFPP_ANY, out_group=ofp.OFPG_ANY, match=parser.OFPMatch())])
        self.routes.clear()
        for key, link in self.links.links.items():
            link.state = 'UNKNOWN'
            if not self.change_link(key, 'ACTIVE', emergency=True):
                return False
        self.port_rates.previous.clear()
        self.flow_rates.previous.clear()
        self.degraded = False
        self.ready = True
        self.refresh_topology()
        self.event('READY', mode=self.mode)
        return True

    def flow_message(self, dp, key, port=None, delete=False):
        parser, ofp = dp.ofproto_parser, dp.ofproto
        match = parser.OFPMatch(eth_type=0x0800, eth_src=key[0], eth_dst=key[1])
        args = dict(datapath=dp, cookie=self.ROUTE_COOKIE, priority=self.ROUTE_PRIORITY,
                    match=match, table_id=0)
        if delete:
            args.update(command=ofp.OFPFC_DELETE_STRICT, cookie_mask=0xffffffffffffffff,
                        out_port=ofp.OFPP_ANY, out_group=ofp.OFPG_ANY)
        else:
            args.update(command=ofp.OFPFC_ADD, idle_timeout=0, hard_timeout=0,
                        instructions=[parser.OFPInstructionActions(ofp.OFPIT_APPLY_ACTIONS,
                                      [parser.OFPActionOutput(port)])])
        return parser.OFPFlowMod(**args)

    def write_path(self, key, path):
        if not path_edges(path) <= self.links.active():
            raise RuntimeError('Path is not active')
        # Diamond alternative simple paths have disjoint interiors. Confirm
        # downstream rules before switching ingress, then remove obsolete rules.
        for index in range(len(path) - 1, -1, -1):
            dpid = path[index]
            port = self.hosts[key[1]]['port'] if index == len(path) - 1 else self.links.port(dpid, path[index + 1])
            dp = self.datapaths[dpid]
            self.confirmed(dp, [self.flow_message(dp, key, port)])
            if not path_edges(path) <= self.links.active():
                raise RuntimeError('Link failed while confirming the new path')

    def migrate(self, key, path, reason):
        old = self.routes.get(key, [])
        if old == path:
            return True
        try:
            self.write_path(key, path)
            for dpid in set(old) - set(path):
                dp = self.datapaths[dpid]
                self.confirmed(dp, [self.flow_message(dp, key, delete=True)])
        except (KeyError, RuntimeError) as exc:
            self.degraded = True
            self.event('MIGRATION_FAILED', error=str(exc))
            # Never sleep after an unconfirmed migration. Best-effort restore.
            if old and path_edges(old) <= self.links.active():
                try:
                    self.write_path(key, old)
                except (KeyError, RuntimeError):
                    self.ready = False
            else:
                self.ready = False
            return False
        self.routes[key] = list(path)
        self.flow_rates.previous.pop((path[0],) + key, None)
        self.event(reason, source_mac=key[0], destination_mac=key[1], old_path=old, new_path=path)
        return True

    def install_path(self, src_mac, dst_mac):
        key = (src_mac, dst_mac)
        if key in self.routes and path_edges(self.routes[key]) <= self.links.active():
            return self.routes[key]
        if src_mac not in self.hosts or dst_mac not in self.hosts:
            return None
        src, dst = self.hosts[src_mac]['switch'], self.hosts[dst_mac]['switch']
        paths = simple_paths(self.links.active(), src, dst)
        if not paths:
            self.emergency_recovery()
            paths = simple_paths(self.links.active(), src, dst)
        if not paths:
            return None
        # A new flow's demand cannot be inferred from its first packet. Admit
        # for availability, measure ingress counters and re-evaluate next round.
        return paths[0] if self.migrate(key, paths[0], 'NEW_ROUTE') else None

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def packet_in(self, ev):
        if not self.ready or self.packet_workers >= 128:
            return
        self.packet_workers += 1
        hub.spawn(self.packet_worker, ev)

    def packet_worker(self, ev):
        try:
            with self.lock:
                if self.ready:
                    super(EnergyRouting, self).packet_in(ev)
        finally:
            self.packet_workers -= 1

    def clear_routes(self):
        super(EnergyRouting, self).clear_routes()
        self.routes.clear()
        self.flow_rates.previous.clear()
        self.low_samples = 0

    def emergency_recovery(self):
        for key, link in self.links.links.items():
            if link.state == 'UNKNOWN':
                self.change_link(key, 'ACTIVE', emergency=True)
        # Wake only sleeping links needed by a disconnected active graph.
        for key, link in self.links.links.items():
            if connected(self.links.active()):
                break
            if link.state == 'SLEEP':
                self.change_link(key, 'ACTIVE', emergency=True)
        self.refresh_topology()
        for key, old in list(self.routes.items()):
            if not path_edges(old) <= self.links.active():
                paths = simple_paths(self.links.active(), old[0], old[-1])
                if paths:
                    self.migrate(key, paths[0], 'FAILURE_RECOVERY')

    def sample(self):
        port_load = {}
        demands = {}
        for dpid, dp in list(self.datapaths.items()):
            parser, ofp = dp.ofproto_parser, dp.ofproto
            rows = self.request(dp, parser.OFPPortStatsRequest(dp, 0, ofp.OFPP_ANY))
            now = time.monotonic()
            for stat in rows:
                if stat.port_no >= ofp.OFPP_MAX:
                    continue
                rate = self.port_rates.update((dpid, stat.port_no), now, stat.rx_bytes, stat.tx_bytes)
                self.append_csv('traffic_stats.csv',
                    ['timestamp', 'switch', 'port', 'rx_bytes', 'tx_bytes', 'rx_mbps', 'tx_mbps', 'utilization', 'valid'],
                    [[time.time(), dpid, stat.port_no, stat.rx_bytes, stat.tx_bytes,
                      rate[0] if rate else None, rate[1] if rate else None,
                      max(rate) / cfg.LINK_CAPACITY_MBPS if rate else None, rate is not None]])
                if rate is not None:
                    port_load[dpid, stat.port_no] = rate
            flows = self.request(dp, parser.OFPFlowStatsRequest(dp, cookie=self.ROUTE_COOKIE,
                                 cookie_mask=0xffffffffffffffff))
            now = time.monotonic()
            for stat in flows:
                key = (stat.match.get('eth_src'), stat.match.get('eth_dst'))
                path = self.routes.get(key)
                if stat.priority != self.ROUTE_PRIORITY or not path or path[0] != dpid:
                    continue
                rate = self.flow_rates.update((dpid,) + key, now, stat.byte_count)
                if rate is not None:
                    demands[key] = rate[0] / cfg.LINK_CAPACITY_MBPS
                    self.append_csv('flow_demands.csv', ['timestamp', 'ingress', 'source_mac', 'destination_mac', 'mbps'],
                                    [[time.time(), dpid, key[0], key[1], rate[0]]])
        loads = {}
        for key, link in self.links.links.items():
            if link.state != 'ACTIVE':
                continue
            a, b = link.endpoints
            if a in port_load and b in port_load:
                # src TX and dst RX observe the same direction; never sum them.
                loads[link.a, link.b] = max(port_load[a][1], port_load[b][0]) / cfg.LINK_CAPACITY_MBPS
                loads[link.b, link.a] = max(port_load[b][1], port_load[a][0]) / cfg.LINK_CAPACITY_MBPS
        return loads, demands

    def optimize(self, loads, demands):
        active = self.links.active()
        complete = (all((a, b) in loads and (b, a) in loads for a, b in active)
                    and len(active) >= 3 and all(k in demands for k in self.routes)
                    and all(l.state in ('ACTIVE', 'SLEEP') for l in self.links.links.values()))
        if not complete or self.degraded:
            self.low_samples = 0
            return
        peak = max(loads.values(), default=0)
        now = time.monotonic()
        if peak < cfg.LOW_UTIL_THRESHOLD:
            if self.last_low_sample is None or now - self.last_low_sample >= cfg.MONITOR_INTERVAL * 0.9:
                self.low_samples += 1
                self.last_low_sample = now
        else:
            self.low_samples = 0
        if not self.optimized:
            return
        # A congested TCLink can drop packets before its forwarded-byte counter
        # reaches 70%. Ingress FlowStats is therefore also used to estimate
        # demand pressure along the CURRENT confirmed routes. Never fabricate
        # traffic or alter the confirmed port readings published to the dashboard.
        demand_loads = {}
        for key, path in self.routes.items():
            demand = demands[key]
            for a, b in zip(path, path[1:]):
                demand_loads[a, b] = demand_loads.get((a, b), 0.0) + demand
        demand_peak = max(demand_loads.values(), default=0.0)
        pressure = max(peak, demand_peak)
        # Reconcile measured throughput with ingress offered demand so the
        # path planner does not mistake upstream packet loss for spare capacity.
        planning_loads = dict(loads)
        for edge_direction, demand in demand_loads.items():
            planning_loads[edge_direction] = max(
                planning_loads.get(edge_direction, 0.0), demand)

        if pressure > cfg.HIGH_UTIL_THRESHOLD:
            # Compare capacity-first assignments. In the old policy, minimizing
            # watts first could reject a useful WAKE even under congestion.
            current = plan(self.routes, demands, planning_loads, active,
                           self.links.links, capacity_limit=False)
            if current is None:
                return
            candidate, wake = current, None
            for key, link in self.links.links.items():
                if link.state != 'SLEEP':
                    continue
                trial = plan(self.routes, demands, planning_loads, active | {key},
                             self.links.links, capacity_limit=False)
                if trial is not None and trial['peak'] < candidate['peak'] - 0.01:
                    candidate, wake = trial, key
            # Wake ONLY if adding the link really improves predicted peak load;
            # keep the existing confirmed port transition and safe migration.
            if wake is not None:
                if not self.change_link(wake, 'ACTIVE', emergency=True):
                    return
                for key, path in candidate['paths'].items():
                    if not self.migrate(key, path, 'CAPACITY_REROUTE'):
                        return
                self.low_samples = 0
                return
            if current['peak'] < pressure - 0.01:
                for key, path in current['paths'].items():
                    if not self.migrate(key, path, 'CAPACITY_REROUTE'):
                        return
                self.low_samples = 0
                return
        if self.low_samples >= cfg.LOW_LOAD_SAMPLES and cfg.ENABLE_LINK_SLEEPING:
            candidate = sleep_plan(self.routes, demands, loads, self.links, now)
            if candidate:
                for key, path in candidate['paths'].items():
                    if not self.migrate(key, path, 'LOW_CONSOLIDATION'):
                        return
                # Recheck connectivity, cooldown and zero route references
                # after all Barrier-confirmed migrations, immediately before sleep.
                self.change_link(candidate['sleep'], 'SLEEP')

    def publish(self, loads, valid=True):
        now = time.time()
        links = []
        for key, link in self.links.links.items():
            u = max(loads[link.a, link.b], loads[link.b, link.a]) if (link.a, link.b) in loads and (link.b, link.a) in loads else None
            watts = link_power(link.state, u) if valid else None
            links.append(dict(id='s{}-s{}'.format(*key), src='s{}'.format(link.a), dst='s{}'.format(link.b),
                              status=link.state, link_state=link.state, capacity=cfg.LINK_CAPACITY_MBPS,
                              utilization=u, mbps=None if u is None else u * cfg.LINK_CAPACITY_MBPS,
                              power_w=watts, last_change_monotonic=link.changed_at))
        total = sum(l['power_w'] for l in links) if all(l['power_w'] is not None for l in links) else None
        self.meter.update(time.monotonic(), total)
        snapshot = dict(timestamp=now, session=self.session, mode=self.mode, ready=self.ready,
                        degraded=self.degraded, links=links, total_power_w=total,
                        energy_j=self.meter.joules, covered_seconds=self.meter.covered_seconds,
                        events=self.event_history[-10:], model='logical_links_v1.0',
                        active_links=len(self.links.active()))
        tmp = self.output / 'state.tmp'
        tmp.write_text(json.dumps(snapshot), encoding='utf-8')
        os.replace(str(tmp), str(self.output / 'state.json'))
        file = self.output / 'power.csv'
        exists = file.exists()
        with file.open('a', newline='', encoding='utf-8') as stream:
            writer = csv.writer(stream)
            if not exists:
                writer.writerow(['timestamp', 'session', 'mode', 'power_w', 'active_links', 'energy_j', 'covered_seconds'])
            writer.writerow([now, self.session, self.mode, total, len(self.links.active()),
                             self.meter.joules, self.meter.covered_seconds])

    def control_loop(self):
        while True:
            started = time.monotonic()
            with self.lock:
                try:
                    if not self.ready and not self.initialize_network():
                        self.publish({}, valid=False)
                    else:
                        self.descriptors()
                        for link in self.links.links.values():
                            if link.state in ('ACTIVE', 'DOWN'):
                                new_state = 'ACTIVE' if all(self.endpoint_up(ep) for ep in link.endpoints) else 'DOWN'
                                if link.state == 'DOWN' and new_state == 'ACTIVE':
                                    link.changed_at = time.monotonic()
                                link.state = new_state
                        self.refresh_topology()
                        self.emergency_recovery()
                        loads, demands = self.sample()
                        self.publish(loads)
                        self.optimize(loads, demands)
                except Exception as exc:
                    self.low_samples = 0
                    self.logger.exception('Control round failed: %s', exc)
                    self.publish({}, valid=False)
            hub.sleep(max(0.1, cfg.MONITOR_INTERVAL - (time.monotonic() - started)))

