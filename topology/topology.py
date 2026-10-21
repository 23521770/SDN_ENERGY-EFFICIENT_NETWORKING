
#!/usr/bin/env python3

from mininet.net import Mininet
from mininet.node import RemoteController, OVSSwitch
from mininet.link import TCLink
from mininet.cli import CLI
from mininet.log import setLogLevel, info


def create_network():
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
        port=6653
    )

    # 4 OpenFlow switches
    switches = {}

    for i in range(1, 5):
        switches[i] = net.addSwitch(
            f's{i}',
            protocols='OpenFlow13'
        )

    # 4 hosts
    hosts = {}

    for i in range(1, 5):
        hosts[i] = net.addHost(
            f'h{i}',
            ip=f'10.0.0.{i}/24'
        )

    # Gắn host vào switch
    for i in range(1, 5):
        net.addLink(hosts[i], switches[i])

    # Topology dạng diamond, có 2 đường thay thế
    links = [
        (1, 2),
        (2, 4),
        (1, 3),
        (3, 4)
    ]

    for src, dst in links:
        net.addLink(
            switches[src],
            switches[dst],
            bw=10,
            delay='5ms'
        )

    info("*** Starting network\n")
    net.start()

    info("*** Network ready\n")
    info("*** Type 'pingall' to test connectivity\n")

    CLI(net)

    info("*** Stopping network\n")
    net.stop()



if __name__ == '__main__':
    setLogLevel('info')
    create_network()
