"""Protocol-order unit tests with a fake transport, not a live OVS test."""
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch
from controller.link_control import LinkControl


def load_adapter():
    modules = {name: ModuleType(name) for name in (
        'ryu', 'ryu.controller', 'ryu.controller.handler', 'ryu.controller.ofp_event',
        'ryu.lib', 'ryu.lib.hub', 'controller.dynamic_routing')}
    handler = modules['ryu.controller.handler']
    handler.MAIN_DISPATCHER = 'main'
    handler.DEAD_DISPATCHER = 'dead'
    handler.set_ev_cls = lambda *a, **k: lambda f: f
    modules['ryu.controller.ofp_event'].__getattr__ = lambda name: name
    modules['controller.dynamic_routing'].DynamicRouting = type('DynamicRouting', (), {})
    path = Path(__file__).resolve().parents[1] / 'controller/energy_routing.py'
    spec = importlib.util.spec_from_file_location('adapter_under_test', path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module.EnergyRouting


Adapter = load_adapter()


class OpenFlowTests(unittest.TestCase):
    def app(self):
        app = Adapter.__new__(Adapter)
        app.links = LinkControl()
        for link in app.links.links.values():
            link.state = 'ACTIVE'
        app.routes = {}
        app.hosts = {'a': {'switch': 1, 'port': 1}, 'd': {'switch': 4, 'port': 1}}
        app.flow_rates = SimpleNamespace(previous={})
        app.event = lambda *a, **k: None
        app.degraded = False
        app.ready = True
        app.low_samples = 0
        app.last_low_sample = None
        app.optimized = True
        app.datapaths = {i: SimpleNamespace(id=i) for i in (1, 2, 3, 4)}
        app.flow_message = lambda dp, key, port=None, delete=False: ('delete' if delete else 'add', dp.id, port)
        return app

    def test_downstream_confirmation_precedes_ingress_then_old_deletion(self):
        app = self.app()
        app.routes['a', 'd'] = [1, 2, 4]
        calls = []
        app.confirmed = lambda dp, msgs: calls.extend(msgs)
        self.assertTrue(app.migrate(('a', 'd'), [1, 3, 4], 'TEST'))
        self.assertEqual(calls, [('add', 4, 1), ('add', 3, 3), ('add', 1, 3), ('delete', 2, None)])
        self.assertEqual(app.routes['a', 'd'], [1, 3, 4])

    def test_barrier_failure_does_not_delete_old_rules(self):
        app = self.app()
        app.routes['a', 'd'] = [1, 2, 4]
        calls = []
        def confirmed(dp, messages):
            calls.extend(messages)
            if dp.id == 3:
                raise RuntimeError('barrier timeout')
        app.confirmed = confirmed
        self.assertFalse(app.migrate(('a', 'd'), [1, 3, 4], 'TEST'))
        self.assertFalse(any(call[0] == 'delete' for call in calls))
        self.assertEqual(app.routes['a', 'd'], [1, 2, 4])
        self.assertTrue(app.degraded)

    def test_port_change_uses_both_endpoints_and_correct_mask(self):
        app = self.app()
        ports = {(1, 2): SimpleNamespace(hw_addr='aa', config=0, state=0),
                 (2, 2): SimpleNamespace(hw_addr='bb', config=0, state=0)}
        app.port_desc = ports
        calls = []
        for dp in app.datapaths.values():
            dp.ofproto = SimpleNamespace(OFPPC_PORT_DOWN=1, OFPPS_LINK_DOWN=1)
            dp.ofproto_parser = SimpleNamespace(OFPPortMod=lambda **kw: kw)
        def confirm(dp, messages):
            for msg in messages:
                calls.append((dp.id, msg['port_no'], msg['mask'], msg['config']))
                ports[dp.id, msg['port_no']].config = msg['config']
        app.confirmed = confirm
        app.descriptors = lambda: None
        self.assertTrue(app.apply_ports(app.links.links[1, 2], 'SLEEP'))
        self.assertEqual(calls, [(1, 2, 1, 1), (2, 2, 1, 1)])
        self.assertTrue(app.apply_ports(app.links.links[1, 2], 'ACTIVE'))
        self.assertEqual(calls[-2:], [(1, 2, 1, 0), (2, 2, 1, 0)])

    def test_multipart_reply_waits_for_final_part(self):
        app = self.app()
        app.pending = {(1, 8): dict(done=False, body=[])}
        dp = SimpleNamespace(id=1, ofproto=SimpleNamespace(OFPMPF_REPLY_MORE=1))
        app.reply(SimpleNamespace(msg=SimpleNamespace(datapath=dp, xid=8, flags=1, body=['a'])))
        self.assertFalse(app.pending[1, 8]['done'])
        app.reply(SimpleNamespace(msg=SimpleNamespace(datapath=dp, xid=8, flags=0, body=['b'])))
        self.assertTrue(app.pending[1, 8]['done'])
        self.assertEqual(app.pending[1, 8]['body'], ['a', 'b'])

    def test_confirmed_rejects_flow_error_even_after_barrier(self):
        app = self.app()
        app.command_ids, app.errors = set(), set()
        def set_xid(msg):
            msg.xid = 7
        dp = SimpleNamespace(id=1, set_xid=set_xid,
                             ofproto_parser=SimpleNamespace(OFPBarrierRequest=lambda dp: 'barrier'))
        dp.send_msg = lambda msg: app.errors.add((1, msg.xid))
        app.request = lambda dp, msg: []
        with self.assertRaises(RuntimeError):
            app.confirmed(dp, [SimpleNamespace()])
        self.assertFalse(app.command_ids)
        self.assertFalse(app.errors)

    def test_high_load_wakes_only_a_link_that_reduces_peak(self):
        app = self.app()
        app.links.links[1, 3].state = 'SLEEP'
        app.routes = {('a', 'c'): [1, 2, 4, 3], ('a', 'd'): [1, 2, 4]}
        demands = {key: .75 for key in app.routes}
        loads = {(a, b): 0.0 for u, v in app.links.active() for a, b in ((u, v), (v, u))}
        loads[1, 2] = loads[2, 4] = 1.5
        loads[4, 3] = .75
        wakes = []
        def change(key, target, emergency=False):
            wakes.append((key, emergency))
            app.links.links[key].state = target
            return True
        app.change_link = change
        app.migrate = lambda key, path, reason: app.routes.update({key: path}) is None
        app.optimize(loads, demands)
        self.assertEqual(wakes, [((1, 3), True)])
        self.assertEqual(app.routes['a', 'c'], [1, 3])

    def test_single_high_aggregate_does_not_wake_unnecessarily(self):
        app = self.app()
        app.links.links[1, 3].state = 'SLEEP'
        app.routes = {('a', 'd'): [1, 2, 4]}
        loads = {(a, b): 0.0 for u, v in app.links.active() for a, b in ((u, v), (v, u))}
        loads[1, 2] = loads[2, 4] = .75
        app.change_link = lambda *a, **k: self.fail('unnecessary wake')
        app.optimize(loads, {('a', 'd'): .75})

    def test_low_consolidation_completes_before_sleep(self):
        app = self.app()
        app.routes = {('a', 'd'): [1, 2, 4]}
        loads = {(a, b): 0.0 for u, v in app.links.active() for a, b in ((u, v), (v, u))}
        loads[1, 2] = loads[2, 4] = .1
        app.low_samples = 2
        slept = []
        app.migrate = lambda key, path, reason: app.routes.update({key: path}) is None
        def sleep(key, target):
            self.assertTrue(app.links.can_sleep(key, app.routes.values(), 1000000000))
            slept.append(key)
            return True
        app.change_link = sleep
        app.optimize(loads, {('a', 'd'): .1})
        self.assertEqual(len(slept), 1)


if __name__ == '__main__':
    unittest.main()
