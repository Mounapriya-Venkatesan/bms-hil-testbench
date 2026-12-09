"""High-voltage (HV) pack-level tests: precharge, isolation monitoring, contactor weld detection.

Plant: a rack of series cells (modeled as a voltage source with internal resistance,
since these tests last seconds), three contactors (main positive, main negative,
precharge relay with resistor), the inverter's DC-link capacitor with passive bleed and
active discharge, insulation resistance from each HV rail to chassis, and an insulation
monitoring device (IMD) that updates once per second.

Device under test: `HVController`, the BMS's contactor and HV-safety state machine.

All values are ILLUSTRATIVE (a ~1,200 V class rack of generic sodium-ion cells); they are
not specifications for any real product. Thresholds such as 100 ohm/V and 60 V are common
industry rules of thumb used here as example requirements, not citations of a standard.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from .plant import ocv

HV_FAULTS = ("PRECHARGE_FAIL", "ISO", "WELD_POS")


@dataclass
class HVPlantConfig:
    n_cells: int = 384
    soc: float = 0.5
    r_cell_ohm: float = 0.005
    r_contact_ohm: float = 0.01
    r_precharge_ohm: float = 100.0
    c_link_f: float = 0.002
    r_bleed_ohm: float = 100e3      # passive bleed resistor across the DC link
    r_discharge_ohm: float = 100.0  # inverter active discharge, on when requested
    r_iso_default_ohm: float = 10e6
    imd_period_s: float = 1.0
    meas_noise: float = 0.002       # relative noise on voltage and IMD readings
    seed: int = 3


@dataclass
class HVConfig:
    name: str = "hv"
    precharge_close_ratio: float = 0.97  # close main+ when V_link >= ratio * V_pack
    precharge_timeout_s: float = 2.0
    precharge_overlap_s: float = 0.05    # keep the precharge relay closed briefly after main+ closes
    iso_trip_ohm_per_v: float = 100.0
    iso_warn_ohm_per_v: float = 500.0
    iso_debounce_s: float = 1.0
    weld_check: bool = True
    weld_check_delay_s: float = 0.5
    weld_v_ratio: float = 0.5

    @classmethod
    def load(cls, path: str | Path) -> "HVConfig":
        d = json.loads(Path(path).read_text()); d.pop("_note", None)
        return cls(**d)

    def to_dict(self) -> dict:
        return asdict(self)


class HVController:
    """Contactor sequencing and HV safety logic (the DUT)."""

    def __init__(self, cfg: HVConfig):
        self.cfg = cfg
        self.state = "OPEN"
        self.t_state = 0.0
        self.cmd = {"main_pos": False, "main_neg": False, "pre": False, "discharge": False}
        self.faults: set[str] = set()
        self.iso_warning = False
        self.iso_timer = 0.0
        self.t_main_closed: float | None = None

    def _open_all(self):
        self.cmd.update(main_pos=False, main_neg=False, pre=False, discharge=True)

    def _enter(self, state, t):
        self.state, self.t_state = state, t

    def step(self, m: dict, dt: float, command: str | None) -> dict:
        c, t = self.cfg, m["t"]
        v_pack, v_link, r_iso = m["v_pack"], m["v_link"], m["r_iso"]

        # insulation monitoring, active whenever the HV bus may be live
        live = self.state in ("PRECHARGE", "CLOSED")
        trip_r, warn_r = c.iso_trip_ohm_per_v * v_pack, c.iso_warn_ohm_per_v * v_pack
        self.iso_warning = r_iso < warn_r
        self.iso_timer = self.iso_timer + dt if (live and r_iso < trip_r) else 0.0
        if self.iso_timer >= c.iso_debounce_s - 1e-9:
            self.faults.add("ISO"); self._open_all(); self._enter("FAULT", t)

        if self.state == "OPEN" and command == "close" and not self.faults:
            self.cmd.update(main_neg=True, pre=True, discharge=False); self._enter("PRECHARGE", t)
        elif self.state == "PRECHARGE":
            if v_link >= c.precharge_close_ratio * v_pack:
                self.cmd["main_pos"] = True; self.t_main_closed = t; self._enter("CLOSED", t)
            elif t - self.t_state > c.precharge_timeout_s:
                self.faults.add("PRECHARGE_FAIL"); self._open_all(); self._enter("FAULT", t)
        elif self.state == "CLOSED":
            if self.cmd["pre"] and t - self.t_state >= c.precharge_overlap_s:
                self.cmd["pre"] = False
            if command == "open":
                if c.weld_check:
                    # open main+ only and discharge the link; if it stays charged, main+ is welded
                    self.cmd.update(main_pos=False, pre=False, discharge=True); self._enter("WELD_CHECK", t)
                else:
                    self._open_all(); self._enter("OPEN", t)
        elif self.state == "WELD_CHECK" and t - self.t_state >= c.weld_check_delay_s:
            if v_link > c.weld_v_ratio * v_pack:
                self.faults.add("WELD_POS")
            self._open_all(); self._enter("FAULT" if self.faults else "OPEN", t)

        return {**self.cmd, "state": self.state, "faults": sorted(self.faults), "iso_warning": self.iso_warning}


@dataclass
class HVPlant:
    cfg: HVPlantConfig
    v_link: float = 0.0
    r_iso_pos: float = field(init=False)
    r_iso_neg: float = field(init=False)

    def __post_init__(self):
        self.r_iso_pos = self.r_iso_neg = self.cfg.r_iso_default_ohm
        self.v_oc = float(self.cfg.n_cells * ocv(self.cfg.soc))
        self.r_pack = self.cfg.n_cells * self.cfg.r_cell_ohm

    def step(self, closed: dict, dt: float, r_short: float | None) -> float:
        """Advance the DC link; returns the current flowing out of the pack (A)."""
        c = self.cfg
        i_pack = 0.0
        if closed["main_neg"] and (closed["main_pos"] or closed["pre"]):
            r_path = self.r_pack + c.r_contact_ohm
            if not closed["main_pos"]:
                r_path += c.r_precharge_ohm
            i_pack = (self.v_oc - self.v_link) / r_path
        g = 1 / c.r_bleed_ohm + (1 / c.r_discharge_ohm if closed["discharge"] else 0.0)
        if r_short is not None:
            g += 1 / r_short
        # exponential update of the link node: C dV/dt = i_pack - g V
        if closed["main_neg"] and (closed["main_pos"] or closed["pre"]):
            gt = g + 1 / r_path
            v_inf = (self.v_oc / r_path) / gt
            self.v_link = v_inf + (self.v_link - v_inf) * np.exp(-gt * dt / c.c_link_f)
        else:
            self.v_link *= np.exp(-g * dt / c.c_link_f)
        return i_pack


def run_hv_case(case: dict, ctrl_cfg: HVConfig, plant_cfg: HVPlantConfig, dt: float = 0.001) -> dict:
    plant = HVPlant(plant_cfg)
    rng = np.random.default_rng(plant_cfg.seed)
    ctrl = HVController(ctrl_cfg)
    faults = case.get("faults", [])
    commands = {round(x["t"] / dt): x["cmd"] for x in case["commands"]}
    n = int(round(case["duration_s"] / dt))
    k_imd = max(1, int(round(plant_cfg.imd_period_s / dt)))
    r_iso_meas = plant_cfg.r_iso_default_ohm
    closed = {"main_pos": False, "main_neg": False, "pre": False, "discharge": False}
    log = {k: [] for k in ("t", "v_link", "i_pack", "main_pos", "main_neg", "pre", "state", "faults", "iso_warning")}
    for k in range(n):
        t = k * dt
        r_short = None
        welded = False
        for f in faults:
            if t >= f.get("t_start", 0.0):
                if f["type"] == "iso_pos": plant.r_iso_pos = f["ohm"]
                elif f["type"] == "iso_neg": plant.r_iso_neg = f["ohm"]
                elif f["type"] == "link_short": r_short = f["ohm"]
                elif f["type"] == "weld_main_pos": welded = True
        if k % k_imd == 0:  # IMD publishes a new reading once per period
            r_iso_meas = min(plant.r_iso_pos, plant.r_iso_neg) * (1 + plant_cfg.meas_noise * rng.standard_normal())
        noise = lambda v: v * (1 + plant_cfg.meas_noise * rng.standard_normal())  # noqa: E731
        m = {"t": t, "v_pack": noise(plant.v_oc), "v_link": noise(plant.v_link), "r_iso": r_iso_meas}
        out = ctrl.step(m, dt, commands.get(k))
        was_pos = closed["main_pos"]
        closed = {"main_pos": out["main_pos"] or (welded and was_pos), "main_neg": out["main_neg"],
                  "pre": out["pre"], "discharge": out["discharge"]}
        i = plant.step(closed, dt, r_short)
        for key, val in (("t", t), ("v_link", plant.v_link), ("i_pack", i), ("main_pos", closed["main_pos"]),
                         ("main_neg", closed["main_neg"]), ("pre", closed["pre"]), ("state", out["state"]),
                         ("faults", tuple(out["faults"])), ("iso_warning", out["iso_warning"])):
            log[key].append(val)
    out = {k: np.asarray(v) for k, v in log.items() if k not in ("faults", "state")}
    out["faults"], out["state"], out["v_oc"] = log["faults"], log["state"], plant.v_oc
    return out


def _first(t, mask):
    idx = np.flatnonzero(mask)
    return None if idx.size == 0 else float(t[idx[0]])


def evaluate_hv(case: dict, log: dict) -> dict:
    e, t = case["expect"], log["t"]
    latched = set(f for fs in log["faults"] for f in fs)
    t_cmd = {x["cmd"]: x["t"] for x in case["commands"]}
    checks, metrics = [], {}

    def add(name, ok, detail):
        checks.append({"check": name, "passed": bool(ok), "detail": detail})

    if e.get("no_faults"):
        add("no HV fault latched", not latched, ", ".join(sorted(latched)) or "none")
    if "closed_within_s" in e:
        tc = _first(t, log["main_pos"])
        dtc = None if tc is None else tc - t_cmd["close"]
        if dtc is not None:
            metrics["precharge_time_s"] = round(dtc, 3)
        add(f"main+ closed within {e['closed_within_s']} s of close command",
            dtc is not None and dtc <= e["closed_within_s"], "never" if dtc is None else f"{dtc:.3f} s")
    if "max_inrush_a" in e:
        k = np.flatnonzero(log["main_pos"])
        peak = float(log["i_pack"][k[0]:k[0] + 50].max()) if k.size else float("nan")
        metrics["inrush_a"] = round(peak, 1)
        add(f"inrush at main+ close <= {e['max_inrush_a']} A", k.size and peak <= e["max_inrush_a"], f"{peak:.1f} A")
    if "precharge_relay_open_at_end" in e:
        add("precharge relay open at end", not log["pre"][-1], "open" if not log["pre"][-1] else "closed")
    if "fault" in e:
        f = e["fault"]
        t_f = None
        for ti, fs in zip(t, log["faults"]):
            if f in fs:
                t_f = float(ti); break
        ref = e.get("fault_ref", "close")
        t_ref = t_cmd.get(ref) if ref in t_cmd else min(x["t_start"] for x in case["faults"])
        d = None if t_f is None else t_f - t_ref
        if d is not None:
            metrics["detect_s"] = round(d, 3)
        add(f"{f} latched within {e['fault_within_s']} s", d is not None and d <= e["fault_within_s"],
            "never" if d is None else f"{d:.3f} s after {ref}")
    if e.get("main_pos_never_closed"):
        add("main+ never closed", not log["main_pos"].any(), "never closed" if not log["main_pos"].any() else "closed")
    if e.get("all_open_at_end"):
        ok = not (log["main_pos"][-1] or log["main_neg"][-1] or log["pre"][-1])
        add("all contactors open at end", ok, "open" if ok else "a contactor is closed")
    if e.get("closed_at_end"):
        add("main contactors closed at end", log["main_pos"][-1] and log["main_neg"][-1], "closed" if log["main_pos"][-1] else "open")
    if "iso_warning" in e:
        w = bool(log["iso_warning"][-1])
        add("insulation warning raised" if e["iso_warning"] else "no insulation warning", w == e["iso_warning"], str(w))
    if "link_below_v" in e:
        lv = e["link_below_v"]
        tb = _first(t, (t >= t_cmd["open"]) & (log["v_link"] < lv["v"]))
        d = None if tb is None else tb - t_cmd["open"]
        if d is not None:
            metrics["discharge_s"] = round(d, 3)
        add(f"DC link below {lv['v']} V within {lv['within_s']} s of open", d is not None and d <= lv["within_s"],
            "never" if d is None else f"{d:.3f} s")
    passed = all(c["passed"] for c in checks)
    return {"id": case["id"], "title": case["title"], "passed": passed, "metrics": metrics,
            "faults_latched": sorted(latched), "checks": checks}


def run_hv_suite(path, cfg: HVConfig, only=None):
    suite = json.loads(Path(path).read_text())
    pc = HVPlantConfig(**suite.get("plant", {}))
    results, logs = [], {}
    for case in suite["cases"]:
        if only and case["id"] not in only:
            continue
        log = run_hv_case(case, cfg, pc, suite.get("dt_s", 0.001))
        results.append(evaluate_hv(case, log)); logs[case["id"]] = log
    return results, logs
