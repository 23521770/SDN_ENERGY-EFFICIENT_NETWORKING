
# scripts/auto_host_discovery.py
# Automatically generate host discovery packets in Mininet

import time
import ipaddress


def discover_hosts(net, delay=3):
    """
    Trigger ARP packets from every Mininet host.

    This is for local SDN experiments.
    ARP replies are not required for discovery.
    """

    time.sleep(delay)
    hosts = net.hosts

    print("*** Automatic Host Discovery started")

    for host in hosts:
        ip = host.IP()

        if not ip:
            continue

        # Use an address in the host's subnet that is
        # different from its own address.
        interface = ipaddress.ip_interface(
            "{}/{}".format(host.IP(), host.defaultIntf().prefixLen)
        )

        target_ip = None

        for address in interface.network.hosts():
            if str(address) != ip:
                target_ip = str(address)
                break

        if target_ip is None:
            continue

        print(
            "*** {} sending ARP request for {}".format(
                host.name, target_ip
            )
        )

        # arping sends ARP requests without needing
        # a working end-to-end IPv4 route.
        host.cmd(
            "arping -I {} -c 1 -w 2 {} "
            ">/dev/null 2>&1".format(
                host.defaultIntf().name,
                target_ip
            )
        )

        time.sleep(0.2)

    print("*** Automatic Host Discovery finished")
