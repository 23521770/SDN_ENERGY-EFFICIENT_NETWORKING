"""Constrained simple-path search for the four-switch diamond.

Demand is measured at each pair's ingress FlowStats entry, per direction.
Unattributed port load is retained as residual load rather than discarded.
"""
from itertools import product
from controller import config as cfg
from controller.link_control import simple_paths, path_edges, connected
from controller.metrics import link_power


def project(routes, demands, measured, assignment):
    loads = dict(measured)
    for key, old in routes.items():
        demand = demands[key]
        for a, b in zip(old, old[1:]):
            loads[a, b] = max(0.0, loads.get((a, b), 0.0) - demand)
    for key, path in assignment.items():
        for a, b in zip(path, path[1:]):
            loads[a, b] = loads.get((a, b), 0.0) + demands[key]
    return loads


def power(active, all_edges, loads):
    return sum(link_power('ACTIVE', max(loads.get((a, b), 0), loads.get((b, a), 0)))
               if (a, b) in active else cfg.P_SLEEP for a, b in all_edges)


def plan(routes, demands, measured, active, all_edges, capacity_limit=True):
    if not connected(active) or any(k not in demands for k in routes):
        return None
    keys = sorted(routes)
    choices = [simple_paths(active, routes[k][0], routes[k][-1]) for k in keys]
    if any(not c for c in choices):
        return None
    best = None
    for paths in product(*choices):
        assignment = dict(zip(keys, paths))
        loads = project(routes, demands, measured, assignment)
        # Any residual on an excluded edge means it cannot safely be slept.
        if any(max(loads.get((a, b), 0), loads.get((b, a), 0)) > 0.001
               for a, b in set(all_edges) - set(active)):
            continue
        peak = max((loads.get((a, b), 0) for a, b in loads if (min(a, b), max(a, b)) in active), default=0)
        if capacity_limit and peak > cfg.MAX_UTIL_AFTER_REROUTE:
            continue
        watts = power(active, all_edges, loads)
        changes = sum(assignment[k] != routes[k] for k in keys)
        score = (watts, peak, changes) if capacity_limit else (peak, watts, changes)
        if best is None or score < best['score']:
            best = dict(paths=assignment, loads=loads, peak=peak, power=watts, score=score)
    return best


def sleep_plan(routes, demands, measured, manager, now):
    active = manager.active()
    before = power(active, manager.links, measured)
    best = None
    for key in sorted(active):
        if now - manager.links[key].changed_at < cfg.LINK_COOLDOWN:
            continue
        candidate = plan(routes, demands, measured, active - {key}, manager.links)
        if candidate and candidate['power'] < before - 1e-6:
            candidate['sleep'] = key
            if best is None or candidate['score'] < best['score']:
                best = candidate
    return best
