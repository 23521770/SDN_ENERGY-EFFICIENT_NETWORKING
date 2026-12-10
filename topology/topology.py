
#!/usr/bin/env python3

from mininet.net import Mininet
from mininet.node import RemoteController, OVSSwitch
from mininet.link import TCLink
from mininet.cli import CLI
from mininet.log import setLogLevel, info
from scripts.auto_host_discovery import discover_hosts
from controller.config import LINK_CAPACITY_MBPS, DIAMOND_LINKS, OPENFLOW_PORT, SWITCH_IDS


def build_network():
    net = Mininet(
        controller=None,
        switch=OVSSwitch,
        link=TCLink,
        autoSetMacs=True
    )

    # Ryu controller trên cùng máy Ubuntu
    c0 = net.addController(
        'c0',
        controller=RemoteController,
        ip='127.0.0.1',
        port=OPENFLOW_PORT
    )

    # Configured OpenFlow switches
    switches = {}

    for i in SWITCH_IDS:
        switches[i] = net.addSwitch(
            f's{i}',
            protocols='OpenFlow13'
        )

    # One host per switch
    hosts = {}

    for i in SWITCH_IDS:
        hosts[i] = net.addHost(
            f'h{i}',
            ip=f'10.0.0.{i}/24'
        )

    # Gắn host vào switch
    for i in SWITCH_IDS:
        net.addLink(hosts[i], switches[i], port1=0, port2=1)

    # Topology dạng diamond, có 2 đường thay thế
    links = DIAMOND_LINKS

    for src, dst, src_port, dst_port in links:
        net.addLink(
            switches[src],
            switches[dst],
            port1=src_port,
            port2=dst_port,
            bw=LINK_CAPACITY_MBPS,
            delay='5ms'
        )

    return net


def start_network(net):
    net.start()
    if not net.waitConnected(timeout=15):
        raise RuntimeError("Switches did not connect to the controller")
    discover_hosts(net, delay=5)
    # Retry while controller recovery and first host discovery finish.
    import time
    for _ in range(6):
        if net.pingAll(timeout='2') == 0:
            return
        time.sleep(2)
    raise RuntimeError("Initial pingall failed; inspect the controller log")


def create_network():
    net = build_network()
    try:
        start_network(net)
        info("*** Network ready; initial pingall passed\n")
        CLI(net)
    finally:
        net.stop()


if __name__ == '__main__':
    setLogLevel('info')
    create_network()
