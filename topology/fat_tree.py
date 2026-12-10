"""Fat-Tree k=4: 20 switches, 16 hosts, 32 inter-switch links.
Run with controller.dynamic_routing and --observe-links.
EnergyRouting requires further adaptation before use.
"""
from mininet.net import Mininet
from mininet.node import RemoteController, OVSSwitch
from mininet.link import TCLink
from mininet.cli import CLI
from mininet.log import setLogLevel
from controller.config import LINK_CAPACITY_MBPS, OPENFLOW_PORT


def build_network():
    net = Mininet(controller=None, switch=OVSSwitch, link=TCLink,
                  autoSetMacs=True)
    net.addController('c0', controller=RemoteController,
                      ip='127.0.0.1', port=OPENFLOW_PORT)
    def switch(i):
        return net.addSwitch('s%d' % i, dpid='%016x' % i,
                             protocols='OpenFlow13')
    core = [switch(i) for i in range(1, 5)]
    for pod in range(4):
        agg = [switch(5 + pod * 4 + i) for i in range(2)]
        edge = [switch(7 + pod * 4 + i) for i in range(2)]
        for a in range(2):
            for c in core[a * 2:a * 2 + 2]:
                net.addLink(agg[a], c, bw=LINK_CAPACITY_MBPS, delay='5ms')
            for e in edge:
                net.addLink(agg[a], e, bw=LINK_CAPACITY_MBPS, delay='5ms')
        for e in range(2):
            for j in range(2):
                i = pod * 4 + e * 2 + j + 1
                host = net.addHost('h%d' % i, ip='10.0.0.%d/24' % i)
                net.addLink(host, edge[e])
    return net


if __name__ == '__main__':
    setLogLevel('info')
    net = build_network()
    try:
        net.start()
        if not net.waitConnected(timeout=30):
            raise RuntimeError('Switch connection timeout')
        CLI(net)
    finally:
        net.stop()
