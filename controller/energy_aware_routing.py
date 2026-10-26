"""Compatibility entry point; use energy_routing.py for new deployments."""
from controller.energy_routing import EnergyRouting


class EnergyAwareRouting(EnergyRouting):
    pass
