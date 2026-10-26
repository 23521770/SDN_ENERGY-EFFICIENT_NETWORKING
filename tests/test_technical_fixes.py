import ast
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from controller.dashboard_data import DEFAULT_LINKS, read_state, read_traffic
from scripts.auto_host_discovery import discover_hosts
from controller.traffic_threshold import TrafficThreshold
from controller.config import LINK_CAPACITY_MBPS

ROOT = Path(__file__).resolve().parents[1]


class DashboardTests(unittest.TestCase):
    def test_100_mbps_capacity_is_used_for_utilization(self):
        measurement = TrafficThreshold(window_size=1).update('s1', 2, 10, 5)
        self.assertAlmostEqual(measurement['utilization'], 0.10)
        self.assertEqual(LINK_CAPACITY_MBPS, 100)
        self.assertTrue(all(link['capacity'] == LINK_CAPACITY_MBPS for link in DEFAULT_LINKS))

    def test_saved_controller_csv_maps_all_links_and_high_load(self):
        traffic = read_traffic(ROOT / 'results/energy_traffic_stats.csv', '')
        self.assertTrue(all(f"{link['dpid1']}-{link['port1']}" in traffic for link in DEFAULT_LINKS))
        self.assertGreater(traffic['1-3'], 8)

    def test_both_csv_formats_use_busiest_direction(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as folder:
            energy = Path(folder) / 'energy.csv'
            fallback = Path(folder) / 'traffic.csv'
            fallback.write_text('dpid,port_no,rx_mbps,tx_mbps,total_mbps\n1,2,8,2,10\n')
            self.assertEqual(read_traffic(energy, fallback), {'1-2': 8})
            energy.write_text('switch,port,rx_mbps,tx_mbps\ns1,2,1,9\ns1,3,0,0\n')
            self.assertEqual(read_traffic(energy, fallback), {'1-2': 9, '1-3': 0})

    def test_invalid_latest_row_is_not_zero_or_old_value(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as folder:
            source = Path(folder) / 'stats.csv'
            source.write_text('switch,port,rx_mbps,tx_mbps\ns1,2,8,2\ns1,2,nan,0\ns2,3,-1,0\n')
            self.assertEqual(read_traffic(source, ''), {})

    def test_missing_data_does_not_report_power_or_idle(self):
        result = read_state(ROOT / 'tests/does-not-exist.json')
        self.assertIsNone(result['total_power_w'])
        self.assertTrue(result['stale'])

    def test_dashboard_ports_match_explicit_topology(self):
        from controller.config import DIAMOND_LINKS
        expected = {(f's{src}', f's{dst}'): port for src, dst, port, _ in DIAMOND_LINKS}
        for link in DEFAULT_LINKS:
            self.assertEqual(expected[link['src'], link['dst']], link['port1'])


class DiscoveryTests(unittest.TestCase):
    @patch('scripts.auto_host_discovery.time.sleep')
    def test_discovery_waits_and_uses_interface_prefix(self, sleep):
        calls = []
        interface = SimpleNamespace(name='h1-eth0', prefixLen=24)
        host = SimpleNamespace(name='h1', IP=lambda: '10.0.0.1',
                               defaultIntf=lambda: interface, cmd=calls.append)
        discover_hosts(SimpleNamespace(hosts=[host]), delay=5)
        self.assertEqual(sleep.call_args_list[0].args, (5,))
        self.assertIn('10.0.0.2', calls[0])
        self.assertIn('h1-eth0', calls[0])


if __name__ == '__main__':
    unittest.main()
