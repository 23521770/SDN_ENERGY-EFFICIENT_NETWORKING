"""Technical Specification v1.0 — shared design parameters.

Energy units are assumed watts per logical link, not
measured hardware power. Utilization is measured separately per direction.
"""

SPEC_VERSION = "1.0"
MONITOR_INTERVAL = 5
LINK_CAPACITY_MBPS = 100.0
LOW_UTIL_THRESHOLD = 0.20
HIGH_UTIL_THRESHOLD = 0.70
MAX_UTIL_AFTER_REROUTE = 0.80
LOW_LOAD_SAMPLES = 3
HIGH_LOAD_SAMPLES = 1
LINK_COOLDOWN = 30

P_IDLE = 2.0
P_MAX = 3.0
P_SLEEP = 0.2

ENABLE_ENERGY_ROUTING = True
ENABLE_LINK_SLEEPING = True
PROTECT_HOST_PORTS = True
PROTECT_CONTROL_PORTS = True
REQUIRE_ALTERNATE_PATH = True

SWITCH_IDS = tuple(range(1, 11))
# source switch, destination switch, source port, destination port
DIAMOND_LINKS = ((1, 2, 2, 2), (2, 3, 3, 2), (1, 4, 3, 2), (2, 5, 4, 2), (3, 6, 3, 2), (4, 5, 3, 3), (5, 6, 4, 3), (4, 7, 4, 2), (5, 8, 5, 2), (5, 9, 6, 2), (6, 10, 4, 2), (7, 8, 3, 3), (8, 9, 4, 3), (9, 10, 4, 3))
OPENFLOW_PORT = 6653
REPLY_TIMEOUT = 4
STALE_AFTER = 15
RESULTS_ROOT = "results"

# Mandatory invariants for subsequent implementation:
# - Check graph connectivity after removing a link, not merely the link count.
# - The 80% constraint applies to optimization; recovery prioritizes service.
# - Confirm flow processing with Barrier replies before removing old flows.
#   A Barrier alone does not confirm successful end-to-end forwarding.
# - Per-link cooldown starts at the last successful transition. Emergency wake
#   may bypass cooldown; the following sleep must respect it.
