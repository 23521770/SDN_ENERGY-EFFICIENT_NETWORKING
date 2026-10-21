
# controller/network_graph.py

import networkx as nx


class NetworkGraph:
    def __init__(self):
        self.graph = nx.DiGraph()

    def update_topology(self, switches, links):
        """
        switches: iterable of switch DPID
        links: iterable of tuples:
               (src_dpid, dst_dpid, src_port, dst_port)
        """

        new_graph = nx.DiGraph()

        for dpid in switches:
            new_graph.add_node(int(dpid))

        for src, dst, src_port, dst_port in links:
            src = int(src)
            dst = int(dst)

            # Reject incomplete links
            if (
                src not in new_graph
                or dst not in new_graph
            ):
                continue

            new_graph.add_edge(
                src,
                dst,
                src_port=int(src_port),
                dst_port=int(dst_port),
                weight=1.0,
                state="ACTIVE"
            )

        self.graph = new_graph

    def get_switches(self):
        return sorted(self.graph.nodes())

    def get_links(self):
        return list(self.graph.edges(data=True))

    def get_port(self, src, dst):
        if self.graph.has_edge(src, dst):
            return self.graph[src][dst]["src_port"]
        return None

    def shortest_path(self, src, dst):
        try:
            return nx.shortest_path(
                self.graph,
                source=src,
                target=dst,
                weight="weight"
            )
        except (
            nx.NetworkXNoPath,
            nx.NodeNotFound
        ):
            return None

    def k_shortest_paths(self, src, dst, k=3):
        try:
            paths = nx.shortest_simple_paths(
                self.graph,
                source=src,
                target=dst,
                weight="weight"
            )

            result = []

            for path in paths:
                result.append(path)
                if len(result) >= k:
                    break

            return result

        except (
            nx.NetworkXNoPath,
            nx.NodeNotFound
        ):
            return []

    def set_link_weight(self, src, dst, weight):
        if self.graph.has_edge(src, dst):
            self.graph[src][dst]["weight"] = float(
                weight
            )
            return True
        return False

    def is_connected(self):
        if self.graph.number_of_nodes() == 0:
            return False

        return nx.is_weakly_connected(
            self.graph
        )

    def summary(self):
        return {
            "switches": self.graph.number_of_nodes(),
            "directed_links": self.graph.number_of_edges(),
            "weakly_connected": self.is_connected()
        }
