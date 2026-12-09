"""Closed-loop test harness: plant + sensors + DUT, fault injection, and pass/fail evaluation."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .bms import BMSConfig
from .dut import DeviceUnderTest, SimDUT
from .plant import PackPlant, PlantConfig, SensorConfig, Sensors, injected_heat


def current_at(t: float, profile: list[dict]) -> float:
    """Piecewise-constant current profile: segments [{"until_s": .., "current_a": ..}, ...]."""
    for seg in profile:
        if t < seg["until_s"]:
            return float(seg["current_a"])
    return 0.0


@dataclass
class RunLog:
    t: list = field(default_factory=list)
    i_cmd: list = field(default_factory=list)
    i_true: list = field(default_factory=list)
    v_true: list = field(default_factory=list)
    ocv_true: list = field(default_factory=list)
    temp_true: list = field(default_factory=list)
    contactor: list = field(default_factory=list)
    faults: list = field(default_factory=list)
    balance: list = field(default_factory=list)

    def arrays(self) -> dict:
        out = {k: np.asarray(v) for k, v in self.__dict__.items() if k != "faults"}
        out["faults"] = list(self.faults)  # tuples of latched fault names, one per step
        return out


def run_case(case: dict, dut: DeviceUnderTest, plant_cfg: PlantConfig, sensor_cfg: SensorConfig,
             dt: float = 0.1, bal_current_a: float = 0.2) -> dict:
    plant = PackPlant(plant_cfg, np.array(case.get("soc0", 0.5)) * np.ones(plant_cfg.n_cells))
    for k, d in case.get("soc_offsets", {}).items():
        plant.soc[int(k) - 1] += d
    faults = case.get("faults", [])
    sensors = Sensors(sensor_cfg, faults)
    commands = {round(c["t"] / dt): c["cmd"] for c in case.get("commands", [])}
    n_steps = int(round(case["duration_s"] / dt))
    log = RunLog()
    closed = True
    bleed = np.zeros(plant_cfg.n_cells)
    bal_a = bal_current_a  # bleed current the balancing resistors draw from a cell
    for k in range(n_steps):
        t = k * dt
        i_cmd = current_at(t, case["profile"])
        i = i_cmd if closed else 0.0  # an open contactor stops pack current
        frame = sensors.measure(t, plant, i, dt)
        out = dut.step(frame, dt, commands.get(k))
        log.t.append(t); log.i_cmd.append(i_cmd); log.i_true.append(i)
        log.v_true.append(plant.terminal_v(i)); log.ocv_true.append(plant.ocv())
        log.temp_true.append(plant.temp_c.copy())
        log.contactor.append(out["contactor_closed"]); log.faults.append(tuple(out["faults"]))
        log.balance.append(np.asarray(out["balance"], bool))
        closed = out["contactor_closed"]
        bleed = np.where(out["balance"], bal_a, 0.0)
        plant.step(i, dt, injected_heat(t, plant_cfg.n_cells, faults), bleed)
    return log.arrays()


# ---------------------------------------------------------------- evaluation

def _first(t: np.ndarray, mask: np.ndarray) -> float | None:
    idx = np.flatnonzero(mask)
    return None if idx.size == 0 else float(t[idx[0]])


def truth_time(kind: str, log: dict, case: dict, cfg: BMSConfig) -> float | None:
    """When the real (plant) hazard first occurred, as opposed to what the BMS measured."""
    t = log["t"]
    if kind == "terminal_above_ov":
        return _first(t, (log["v_true"] > cfg.ov_v).any(axis=1))
    if kind == "ocv_below_uv":
        return _first(t, (log["ocv_true"] < cfg.uv_v).any(axis=1))
    if kind == "current_above_oc":
        return _first(t, (log["i_cmd"] > cfg.oc_discharge_a) | (log["i_cmd"] < -cfg.oc_charge_a))
    if kind == "temp_above_ot":
        return _first(t, (log["temp_true"] > cfg.ot_c).any(axis=1))
    if kind == "fault_start":
        return min(f.get("t_start", f.get("t")) for f in case["faults"])
    raise ValueError(f"unknown truth kind {kind}")


def overshoot(kind: str, log: dict, k: int, cfg: BMSConfig) -> float:
    """How far the TRUE plant value was past the protection limit at step k (negative = still inside)."""
    if kind == "terminal_above_ov":
        return float(log["v_true"][k].max() - cfg.ov_v)
    if kind == "ocv_below_uv":
        return float(cfg.uv_v - log["ocv_true"][k].min())
    if kind == "temp_above_ot":
        return float(log["temp_true"][k].max() - cfg.ot_c)
    raise ValueError(f"no overshoot measure for {kind}")


def evaluate(case: dict, log: dict, cfg: BMSConfig) -> dict:
    exp = case["expect"]
    t = log["t"]
    contactor = log["contactor"]
    latched = set(f for fs in log["faults"] for f in fs)
    checks: list[tuple[str, bool, str]] = []
    metrics: dict = {}

    if exp.get("no_trip"):
        checks.append(("no fault latched", not latched, ", ".join(sorted(latched)) or "none"))
        checks.append(("contactor closed for whole run", bool(contactor.all()),
                       "opened at %.1f s" % _first(t, ~contactor) if not contactor.all() else "closed"))

    if "trip" in exp:
        tr = exp["trip"]
        t_truth = truth_time(tr["truth"], log, case, cfg)
        i_open = np.flatnonzero(~contactor)
        tripped = tr["fault"] in latched and i_open.size > 0
        checks.append((f"{tr['fault']} fault latched", tr["fault"] in latched, ", ".join(sorted(latched)) or "none"))
        checks.append(("contactor opened", i_open.size > 0, "at %.1f s" % t[i_open[0]] if i_open.size else "never"))
        if t_truth is None:
            # The plant never reached the hazard: fine if the BMS tripped first (conservative), else the test is invalid.
            checks.append(("tripped before hazard reached in plant", tripped,
                           "hazard never reached" + ("" if tripped else "; test invalid")))
        elif i_open.size:
            k = i_open[0]
            resp = float(t[k] - t_truth)
            metrics["response_s"] = round(resp, 3)
            if "max_response_s" in tr:
                checks.append((f"contactor opened within {tr['max_response_s']} s of hazard",
                               resp <= tr["max_response_s"], f"{resp:+.2f} s"))
            if "max_overshoot" in tr:
                over = overshoot(tr["truth"], log, k, cfg)
                metrics["overshoot"] = round(over, 4)
                checks.append((f"true value past limit by <= {tr['max_overshoot']} at trip",
                               over <= tr["max_overshoot"], f"{over:+.4f}"))
        if "only" in tr:
            extra = latched - set(tr["only"])
            checks.append(("no other faults latched", not extra, ", ".join(sorted(extra)) or "none"))

    if "balance" in exp:
        b = exp["balance"]
        want = {c - 1 for c in b["cells"]}
        used = set(np.flatnonzero(log["balance"].any(axis=0)))
        checks.append(("balancing only on " + ",".join(map(str, b["cells"])), used == want,
                       "cells " + (",".join(str(c + 1) for c in sorted(used)) or "none")))
        spread0 = np.ptp(log["ocv_true"][0]); spread1 = np.ptp(log["ocv_true"][-1])
        red = 1 - spread1 / spread0
        metrics.update(ocv_spread_start_mv=round(float(spread0) * 1000, 1), ocv_spread_end_mv=round(float(spread1) * 1000, 1))
        checks.append((f"cell OCV spread reduced by >= {b['spread_reduction_min']:.0%}",
                       red >= b["spread_reduction_min"], f"{spread0*1000:.1f} -> {spread1*1000:.1f} mV ({red:.0%})"))

    if "latch" in exp:
        la = exp["latch"]
        t_open = _first(t, ~contactor)
        if t_open is None:
            checks.append(("fault tripped before reset tests", False, "never opened"))
        else:
            win = (t >= t_open) & (t < la["reset_accepted_at"])
            checks.append((f"stays open through rejected reset at {la['reset_rejected_at']} s",
                           bool((~contactor[win]).all()), "ok" if (~contactor[win]).all() else "closed early"))
            after = t >= la["reset_accepted_at"] + 0.2
            checks.append((f"closes after reset at {la['reset_accepted_at']} s",
                           bool(contactor[after].all()), "ok" if contactor[after].all() else "still open"))

    checks = [(c, bool(ok), d) for c, ok, d in checks]  # plain bools for JSON
    passed = all(ok for _, ok, _ in checks)
    return {"id": case["id"], "title": case["title"], "passed": passed, "metrics": metrics,
            "faults_latched": sorted(latched),
            "checks": [{"check": c, "passed": ok, "detail": d} for c, ok, d in checks]}


def run_suite(suite_path: str | Path, cfg: BMSConfig, dt: float = 0.1, only: list[str] | None = None,
              dut_factory=None) -> tuple[list[dict], dict]:
    """dut_factory(cfg, n_cells) -> DeviceUnderTest; defaults to the in-process Python BMS."""
    suite = json.loads(Path(suite_path).read_text())
    plant_cfg = PlantConfig(**suite.get("plant", {}))
    sensor_cfg = SensorConfig(**suite.get("sensors", {}))
    results, logs = [], {}
    for case in suite["cases"]:
        if only and case["id"] not in only:
            continue
        dut = (dut_factory or SimDUT)(cfg, plant_cfg.n_cells)
        log = run_case(case, dut, plant_cfg, sensor_cfg, dt, cfg.bal_current_a)
        if hasattr(dut, "close"):
            dut.close()
        results.append(evaluate(case, log, cfg))
        logs[case["id"]] = log
    return results, logs
