"""Battery pack plant model and sensor layer.

Cell model: open-circuit voltage (OCV) lookup + series resistance R0 + one RC pair
(equivalent circuit model), with a lumped thermal model per cell.
Sign convention: current I > 0 is DISCHARGE, I < 0 is CHARGE.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

# Illustrative OCV curve for a generic sodium-ion cell (sloped, 1.5-3.95 V window).
OCV_SOC = np.array([0.00, 0.05, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90, 0.95, 1.00])
OCV_V = np.array([1.50, 2.20, 2.50, 2.75, 2.90, 3.00, 3.10, 3.20, 3.32, 3.45, 3.62, 3.75, 3.95])


def ocv(soc: np.ndarray | float) -> np.ndarray:
    """Open-circuit voltage (V) from state of charge (0..1); clamps outside the table."""
    return np.interp(soc, OCV_SOC, OCV_V)


@dataclass
class PlantConfig:
    n_cells: int = 16
    capacity_ah: float = 10.0
    r0_ohm: float = 0.005
    r1_ohm: float = 0.003
    tau1_s: float = 30.0
    thermal_mass_j_per_k: float = 200.0
    h_w_per_k: float = 0.5
    t_ambient_c: float = 25.0
    capacity_spread: float = 0.01  # 1-sigma relative cell-to-cell variation
    r0_spread: float = 0.05
    seed: int = 1


@dataclass
class PackPlant:
    cfg: PlantConfig
    soc0: np.ndarray
    cap_ah: np.ndarray = field(init=False)
    r0: np.ndarray = field(init=False)
    soc: np.ndarray = field(init=False)
    v_rc: np.ndarray = field(init=False)
    temp_c: np.ndarray = field(init=False)

    def __post_init__(self):
        c, n = self.cfg, self.cfg.n_cells
        rng = np.random.default_rng(c.seed)
        self.cap_ah = c.capacity_ah * (1 + c.capacity_spread * rng.standard_normal(n))
        self.r0 = c.r0_ohm * (1 + c.r0_spread * rng.standard_normal(n))
        self.soc = np.broadcast_to(np.asarray(self.soc0, float), (n,)).copy()
        self.v_rc = np.zeros(n)
        self.temp_c = np.full(n, c.t_ambient_c)

    def step(self, current_a: float, dt: float, heat_w: np.ndarray, bleed_a: np.ndarray) -> None:
        """Advance the pack by dt seconds with pack current and per-cell injected heat / bleed."""
        c = self.cfg
        cell_i = current_a + bleed_a  # bleed resistors draw extra discharge current from a cell
        self.soc = np.clip(self.soc - cell_i * dt / (3600.0 * self.cap_ah), 0.0, 1.0)
        a = np.exp(-dt / c.tau1_s)
        self.v_rc = self.v_rc * a + current_a * c.r1_ohm * (1 - a)
        q = current_a ** 2 * self.r0 + self.v_rc ** 2 / c.r1_ohm + heat_w
        self.temp_c = self.temp_c + dt * (q - c.h_w_per_k * (self.temp_c - c.t_ambient_c)) / c.thermal_mass_j_per_k

    def ocv(self) -> np.ndarray:
        return ocv(self.soc)

    def terminal_v(self, current_a: float) -> np.ndarray:
        return self.ocv() - current_a * self.r0 - self.v_rc


@dataclass
class SensorConfig:
    v_noise_v: float = 0.002
    v_lsb_v: float = 0.001
    t_noise_c: float = 0.2
    i_noise_a: float = 0.05
    seed: int = 2


class Sensors:
    """Measurement layer: noise, quantization, and injected sensor faults."""

    def __init__(self, cfg: SensorConfig, faults: list[dict]):
        self.cfg = cfg
        self.rng = np.random.default_rng(cfg.seed)
        self.faults = faults

    def measure(self, t: float, plant: PackPlant, current_a: float, dt: float) -> dict:
        c = self.cfg
        n = plant.cfg.n_cells
        v = plant.terminal_v(current_a) + c.v_noise_v * self.rng.standard_normal(n)
        v = np.round(v / c.v_lsb_v) * c.v_lsb_v
        temp = plant.temp_c + c.t_noise_c * self.rng.standard_normal(n)
        i = current_a + c.i_noise_a * self.rng.standard_normal()
        for f in self.faults:
            k = f.get("cell", 1) - 1
            if f["type"] == "v_sensor_open" and t >= f["t_start"]:
                v[k] = 0.0
            elif f["type"] == "v_glitch" and f["t"] <= t < f["t"] + dt:
                v[k] = f["value"]
            elif f["type"] == "t_sensor_open" and t >= f["t_start"]:
                temp[k] = -55.0
        return {"t": t, "current_a": float(i), "cell_v": v, "cell_t": temp}


def injected_heat(t: float, n: int, faults: list[dict]) -> np.ndarray:
    q = np.zeros(n)
    for f in faults:
        if f["type"] == "heat" and f["t_start"] <= t < f.get("t_end", np.inf):
            q[f["cell"] - 1] += f["watts"]
    return q
