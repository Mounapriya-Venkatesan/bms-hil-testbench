"""bmstest: closed-loop functional test bench for a battery management system (BMS).

A simulated battery pack (the plant) and a BMS (the device under test) run in a
closed loop at a fixed time step. Test cases inject faults, and the harness checks
the BMS response against pass/fail criteria.

All cell parameters are ILLUSTRATIVE values for a generic sodium-ion cell. They are
not specifications of any real cell, pack, or company product.
"""

__version__ = "0.1.0"
