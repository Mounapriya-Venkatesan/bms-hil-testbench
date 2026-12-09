"""BMS logic: the device under test (DUT) when run in simulation.

Protections: cell overvoltage (OV), cell undervoltage (UV), overcurrent (OC),
overtemperature (OT), and sensor plausibility faults (SENSOR_V, SENSOR_T).
Every protection is debounced, trips open the main contactor, and latches until a
reset command arrives while no fault condition is present. Passive balancing bleeds
the highest cells at rest, using low-pass-filtered cell voltages so that sensor
noise does not toggle the bleed resistors.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

FAULTS = ("OV", "UV", "OC", "OT", "SENSOR_V", "SENSOR_T")


@dataclass
class BMSConfig:
    name: str = "bms"
    ov_v: float = 4.00
    uv_v: float = 2.00
    oc_discharge_a: float = 40.0
    oc_charge_a: float = 20.0
    ot_c: float = 50.0
    ot_reset_hyst_c: float = 5.0
    v_debounce_s: float = 0.5
    i_debounce_s: float = 0.1
    t_debounce_s: float = 1.0
    sensor_debounce_s: float = 0.5
    uv_ir_compensation: bool = True  # add I * R0_est back before the UV compare
    r0_est_ohm: float = 0.005
    v_plausible_min_v: float = 0.5
    v_plausible_max_v: float = 5.0
    t_plausible_min_c: float = -40.0
    t_plausible_max_c: float = 125.0
    bal_delta_v: float = 0.010
    bal_min_v: float = 3.0
    bal_max_abs_current_a: float = 1.0
    bal_current_a: float = 0.2
    bal_filter_tau_s: float = 5.0  # low-pass filter on cell voltages used for balancing decisions

    @classmethod
    def load(cls, path: str | Path) -> "BMSConfig":
        d = json.loads(Path(path).read_text())
        d.pop("_note", None)
        return cls(**d)

    def to_dict(self) -> dict:
        return asdict(self)


class BMS:
    def __init__(self, cfg: BMSConfig, n_cells: int):
        self.cfg = cfg
        self.n = n_cells
        self.contactor_closed = True
        self.latched: set[str] = set()
        self.timers = {f: 0.0 for f in FAULTS}
        self.balance = np.zeros(n_cells, bool)
        self.v_filt: np.ndarray | None = None

    def conditions(self, frame: dict) -> dict[str, bool]:
        c = self.cfg
        v, temp, i = frame["cell_v"], frame["cell_t"], frame["current_a"]
        v_ok = (v >= c.v_plausible_min_v) & (v <= c.v_plausible_max_v)
        t_ok = (temp >= c.t_plausible_min_c) & (temp <= c.t_plausible_max_c)
        v_uv = v + max(i, 0.0) * c.r0_est_ohm if c.uv_ir_compensation else v
        return {
            "OV": bool(np.any(v_ok & (v > c.ov_v))),
            "UV": bool(np.any(v_ok & (v_uv < c.uv_v))),
            "OC": i > c.oc_discharge_a or i < -c.oc_charge_a,
            "OT": bool(np.any(t_ok & (temp > c.ot_c))),
            "SENSOR_V": bool(np.any(~v_ok)),
            "SENSOR_T": bool(np.any(~t_ok)),
        }

    def _debounce(self, f: str) -> float:
        c = self.cfg
        return {"OV": c.v_debounce_s, "UV": c.v_debounce_s, "OC": c.i_debounce_s, "OT": c.t_debounce_s,
                "SENSOR_V": c.sensor_debounce_s, "SENSOR_T": c.sensor_debounce_s}[f]

    def step(self, frame: dict, dt: float, command: str | None = None) -> dict:
        c = self.cfg
        cond = self.conditions(frame)
        for f in FAULTS:
            self.timers[f] = self.timers[f] + dt if cond[f] else 0.0
            if self.timers[f] >= self._debounce(f) - 1e-9:
                self.latched.add(f)
        if command == "reset":
            temp = frame["cell_t"]
            hot = bool(np.any(temp > c.ot_c - c.ot_reset_hyst_c))
            if not any(cond.values()) and not hot:
                self.latched.clear()
        self.contactor_closed = not self.latched

        v, i = frame["cell_v"], frame["current_a"]
        a = min(1.0, dt / c.bal_filter_tau_s)
        self.v_filt = v.copy() if self.v_filt is None else self.v_filt + a * (v - self.v_filt)
        v_ok = (v >= c.v_plausible_min_v) & (v <= c.v_plausible_max_v)
        v = self.v_filt
        self.balance[:] = False
        if not self.latched and abs(i) < c.bal_max_abs_current_a and v_ok.any():
            vmin = v[v_ok].min()
            self.balance = v_ok & (v - vmin > c.bal_delta_v) & (v > c.bal_min_v)
        return {"contactor_closed": self.contactor_closed, "faults": sorted(self.latched),
                "balance": self.balance.copy()}
