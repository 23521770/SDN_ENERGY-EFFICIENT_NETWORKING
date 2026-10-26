import csv
import json
import tempfile
import unittest
from pathlib import Path
from controller import config as cfg
from controller.metrics import CounterRates, EnergyMeter, link_power
from controller.link_control import LinkControl, connected, simple_paths, path_edges
from controller.routing_policy import plan, sleep_plan, project
from controller.traffic_threshold import TrafficThreshold
from controller.dashboard_data import read_state
from scripts.benchmark import trial_plan, phases, power_window, udp_result
from scripts.connectivity import ping_summary

ROOT = Path(__file__).resolve().parent


def manager():
    result = LinkControl()
    for link in result.links.values():
        link.state = 'ACTIVE'
    return result


def zero_loads(edges):
    return {direction: 0.0 for a, b in edges for direction in ((a, b), (b, a))}


class MetricTests(unittest.TestCase):
    def test_directions_and_counter_reset(self):
        rate = CounterRates()
        self.assertIsNone(rate.update('p', 0, 0, 0))
        self.assertEqual(rate.update('p', 5, 6250000, 12500000), (10, 20))
        self.assertIsNone(rate.update('p', 10, 0, 0))
        self.assertEqual(rate.update('p', 15, 6250000, 0), (10, 0))
        self.assertIsNone(rate.update('p', 15, 6250000, 0))
        self.assertIsNone(rate.update('p', 40, 12500000, 0))

    def test_threshold_boundaries_and_confirmation(self):
        threshold = TrafficThreshold()
        self.assertEqual(threshold.update('s1', 2, 20, 0)['state'], 'MEDIUM')
        self.assertEqual(threshold.update('s1', 2, 70, 0)['state'], 'MEDIUM')
        self.assertEqual(threshold.update('s1', 2, 70.1, 0)['state'], 'HIGH')
        self.assertFalse(threshold.update('s1', 2, 10, 0)['low_confirmed'])
        self.assertFalse(threshold.update('s1', 2, 10, 0)['low_confirmed'])
        self.assertTrue(threshold.update('s1', 2, 10, 0)['low_confirmed'])
        threshold.update('s1', 2, 40, 0)
        self.assertFalse(threshold.update('s1', 2, 10, 0)['low_confirmed'])

    def test_power_and_energy_gaps(self):
        self.assertEqual(link_power('ACTIVE', .5), 2.5)
        self.assertEqual(link_power('ACTIVE', 1.5), 3)
        self.assertEqual(link_power('SLEEP'), .2)
        self.assertIsNone(link_power('DOWN', 0))
        meter = EnergyMeter()
        meter.update(0, 8)
        self.assertEqual(meter.update(5, 6.2), 40)
        self.assertEqual(meter.update(10, 6.2), 71)
        meter.update(15, None)
        self.assertEqual(meter.update(20, 6.2), 102)


class LinkTests(unittest.TestCase):
    def test_connectivity_and_protected_endpoints(self):
        links = manager()
        self.assertTrue(connected(links.active()))
        self.assertFalse(connected({(1, 2), (1, 3)}))
        self.assertTrue(all(port != 1 for l in links.links.values() for _, port in l.endpoints))
        self.assertTrue(links.transition((1, 2), 'SLEEP', 31, lambda l, t: True))
        # Three active links is not a sufficient guard by itself: no second
        # removal can leave all four switches connected in this diamond.
        for key in links.active():
            self.assertFalse(links.can_sleep(key, [], 100))

    def test_route_references_block_sleep(self):
        links = manager()
        self.assertFalse(links.can_sleep((1, 2), [[1, 2, 4]], 100))
        self.assertTrue(links.can_sleep((1, 2), [[1, 3, 4]], 100))

    def test_cooldown_starts_on_confirmation_and_emergency_wake(self):
        links = manager()
        links.clock = lambda: 40
        self.assertFalse(links.transition((1, 2), 'SLEEP', 29, lambda l, t: True))
        self.assertTrue(links.transition((1, 2), 'SLEEP', 31, lambda l, t: True))
        self.assertEqual(links.links[1, 2].changed_at, 40)
        self.assertFalse(links.transition((1, 2), 'ACTIVE', 41, lambda l, t: True))
        links.clock = lambda: 45
        self.assertTrue(links.transition((1, 2), 'ACTIVE', 41, lambda l, t: True, emergency=True))
        self.assertFalse(links.can_sleep((1, 2), [], 74))
        self.assertTrue(links.can_sleep((1, 2), [], 75))

    def test_partial_sleep_rolls_back_without_false_success(self):
        links = manager()
        calls = []
        def apply(link, target):
            calls.append((link.endpoints, target))
            return target == 'ACTIVE'
        self.assertFalse(links.transition((1, 2), 'SLEEP', 40, apply))
        self.assertEqual([c[1] for c in calls], ['SLEEP', 'ACTIVE'])
        self.assertEqual(links.links[1, 2].state, 'ACTIVE')

    def test_another_link_failure_during_sleep_triggers_rollback(self):
        links = manager()
        calls = []
        def apply(link, target):
            calls.append(target)
            if target == 'SLEEP':
                links.links[3, 4].state = 'DOWN'
            return True
        self.assertFalse(links.transition((1, 2), 'SLEEP', 40, apply))
        self.assertEqual(calls, ['SLEEP', 'ACTIVE'])
        self.assertTrue(connected(links.active()))


class PolicyTests(unittest.TestCase):
    def test_low_load_sleeps_one_link_and_preserves_all_hosts(self):
        links = manager()
        routes = {('a', 'd'): [1, 2, 4], ('d', 'a'): [4, 2, 1]}
        demands = {('a', 'd'): .1, ('d', 'a'): .01}
        loads = project({}, {}, zero_loads(links.active()), {})
        for key, path in routes.items():
            for a, b in zip(path, path[1:]):
                loads[a, b] += demands[key]
        candidate = sleep_plan(routes, demands, loads, links, 31)
        self.assertIsNotNone(candidate)
        remaining = links.active() - {candidate['sleep']}
        self.assertTrue(connected(remaining))
        self.assertTrue(all(path_edges(p) <= remaining for p in candidate['paths'].values()))
        self.assertLess(candidate['power'], 8.3)
        self.assertLessEqual(candidate['peak'], .8)

    def test_overloaded_tree_rejected_and_wake_allows_split(self):
        links = manager()
        active = links.active() - {(1, 3)}
        routes = {('a', 'c'): [1, 2, 4, 3], ('a', 'd'): [1, 2, 4]}
        demands = {key: .75 for key in routes}
        loads = zero_loads(links.active())
        for key, path in routes.items():
            for a, b in zip(path, path[1:]):
                loads[a, b] += demands[key]
        self.assertIsNone(plan(routes, demands, loads, active, links.links))
        candidate = plan(routes, demands, loads, links.active(), links.links)
        self.assertIsNotNone(candidate)
        self.assertAlmostEqual(candidate['peak'], .75)

    def test_single_75_percent_flow_cannot_reduce_peak_by_moving(self):
        links = manager()
        routes = {('a', 'd'): [1, 2, 4]}
        loads = zero_loads(links.active())
        loads[1, 2] = loads[2, 4] = .75
        result = plan(routes, {('a', 'd'): .75}, loads, links.active(), links.links)
        self.assertAlmostEqual(result['peak'], .75)

    def test_residual_untracked_traffic_prevents_sleep(self):
        links = manager()
        loads = {key: .1 for key in zero_loads(links.active())}
        self.assertIsNone(sleep_plan({}, {}, loads, links, 40))

    def test_missing_flow_demand_prevents_optimization(self):
        links = manager()
        self.assertIsNone(sleep_plan({('a', 'd'): [1, 2, 4]}, {}, zero_loads(links.active()), links, 40))

    def test_paths_are_simple_and_recovery_can_exceed_80_percent(self):
        links = manager()
        for path in simple_paths(links.active(), 1, 4):
            self.assertEqual(len(path), len(set(path)))
        routes = {('a', 'd'): [1, 2, 4]}
        loads = zero_loads(links.active())
        loads[1, 2] = loads[2, 4] = .95
        active = links.active() - {(1, 3)}
        self.assertIsNone(plan(routes, {('a', 'd'): .95}, loads, active, links.links))
        self.assertIsNotNone(plan(routes, {('a', 'd'): .95}, loads, active, links.links, capacity_limit=False))


class ArtifactTests(unittest.TestCase):
    def test_ping_summary_reports_consecutive_missing_replies(self):
        text = ('64 bytes from 10.0.0.4: icmp_seq=1 ttl=64 time=1 ms\n'
                '64 bytes from 10.0.0.4: icmp_seq=4 ttl=64 time=1 ms\n'
                '5 packets transmitted, 2 received, 60% packet loss\n')
        result = ping_summary(text)
        self.assertEqual(result['loss_percent'], 60)
        self.assertAlmostEqual(result['max_missing_reply_seconds'], .4)
        self.assertFalse(ping_summary('no response')['valid'])

    def test_stale_dashboard_does_not_show_power(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            file = Path(directory) / 'state.json'
            file.write_text(json.dumps(dict(timestamp=100, model='logical_links_v1.0',
                                           links=[{}] * 4, total_power_w=6.2)))
            self.assertFalse(read_state(file, now=105)['stale'])
            self.assertTrue(read_state(file, now=116)['stale'])
            self.assertIsNone(read_state(file, now=116)['total_power_w'])

    def test_benchmark_has_24_unique_balanced_trials(self):
        trials = trial_plan()
        self.assertEqual(len(trials), 24)
        self.assertEqual(len({t['id'] for t in trials}), 24)
        for scenario in ('low', 'medium', 'high', 'step'):
            for mode in ('baseline', 'energy'):
                self.assertEqual(sum(t['scenario'] == scenario and t['mode'] == mode for t in trials), 3)
        self.assertEqual(phases('step', 180), [(10, 60), (75, 60), (10, 60)])

    def test_energy_clips_window_and_rejects_missing_coverage(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            file = Path(directory) / 'power.csv'
            file.write_text('timestamp,session,power_w,active_links\n0,x,8,4\n5,x,6.2,3\n10,x,6.2,3\n')
            result = power_window(file, 2, 8)
            self.assertAlmostEqual(result['energy_j'], 3 * 8 + 3 * 6.2)
            self.assertAlmostEqual(result['energy_coverage'], 1)
            self.assertIsNone(power_window(file, 2, 15)['energy_j'])

    def test_receiver_metrics_are_required(self):
        with self.assertRaises(RuntimeError):
            udp_result({'end': {'sum_sent': {'bytes': 1}}})


if __name__ == '__main__':
    unittest.main()
