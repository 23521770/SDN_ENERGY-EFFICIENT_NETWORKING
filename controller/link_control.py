"""Persistent physical map and confirmed logical-link state transitions.

Only known inter-switch endpoints can be modified. The adapter must confirm
both endpoint configs before returning success. Transitional/faulted links
are never offered to an optimization plan.
"""
from dataclasses import dataclass
from controller import config as cfg


def edge(a, b):
    return tuple(sorted((a, b)))


def path_edges(path):
    return {edge(a, b) for a, b in zip(path, path[1:])}


def simple_paths(edges, src, dst):
    adjacency = {s: [] for s in cfg.SWITCH_IDS}
    for a, b in edges:
        adjacency[a].append(b)
        adjacency[b].append(a)
    result = []
    def walk(path):
        if path[-1] == dst:
            result.append(path)
            return
        for nxt in sorted(adjacency.get(path[-1], [])):
            if nxt not in path:
                walk(path + [nxt])
    walk([src])
    return sorted(result, key=lambda p: (len(p), p))


def connected(edges):
    return all(simple_paths(edges, cfg.SWITCH_IDS[0], s) for s in cfg.SWITCH_IDS)


@dataclass
class Link:
    a: int
    b: int
    pa: int
    pb: int
    state: str = 'UNKNOWN'
    changed_at: float = 0.0

    @property
    def key(self):
        return edge(self.a, self.b)

    @property
    def endpoints(self):
        return ((self.a, self.pa), (self.b, self.pb))


class LinkControl:
    def __init__(self):
        self.links = {edge(a, b): Link(a, b, pa, pb) for a, b, pa, pb in cfg.DIAMOND_LINKS}

    def active(self):
        return {key for key, link in self.links.items() if link.state == 'ACTIVE'}

    def port(self, src, dst):
        link = self.links[edge(src, dst)]
        return link.pa if src == link.a else link.pb

    def can_sleep(self, key, paths, now):
        link = self.links[key]
        return (cfg.ENABLE_LINK_SLEEPING and link.state == 'ACTIVE'
                and now - link.changed_at >= cfg.LINK_COOLDOWN
                and connected(self.active() - {key})
                and not any(key in path_edges(path) for path in paths))

    def transition(self, key, target, now, apply, paths=(), emergency=False):
        link = self.links[key]
        if target == 'SLEEP':
            if not self.can_sleep(key, paths, now):
                return False
        elif target == 'ACTIVE':
            if link.state not in ('SLEEP', 'UNKNOWN', 'DOWN'):
                return False
            if not emergency and now - link.changed_at < cfg.LINK_COOLDOWN:
                return False
        else:
            raise ValueError('Unsupported link state')
        link.state = 'SLEEPING' if target == 'SLEEP' else 'WAKING'
        applied = apply(link, target)
        # A different link may fail while the adapter waits for confirmations.
        # Recheck the remaining active graph before committing a successful sleep.
        if applied and (target != 'SLEEP' or connected(self.active())):
            link.state = target
            # apply can take seconds; adapter supplies a monotonic completion clock.
            link.changed_at = self.clock() if hasattr(self, 'clock') else now
            return True
        link.state = 'UNKNOWN'
        # Partial sleep must be undone at BOTH endpoints. Unknown stays protected.
        if target == 'SLEEP' and apply(link, 'ACTIVE'):
            link.state = 'ACTIVE'
            link.changed_at = self.clock() if hasattr(self, 'clock') else now
        return False
