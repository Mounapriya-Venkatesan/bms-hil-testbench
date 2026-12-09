import json
from pathlib import Path

import numpy as np
import pytest

from bmstest import dut as D
from bmstest.__main__ import main
from bmstest.bms import BMS, BMSConfig
from bmstest.harness import run_case, run_suite
from bmstest.plant import PackPlant, PlantConfig, SensorConfig, ocv

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "suites" / "protection_suite.json"
V1 = BMSConfig.load(ROOT / "configs" / "bms_v1_baseline.json")
V2 = BMSConfig.load(ROOT / "configs" / "bms_v2.json")


def frame(v=3.1, t=25.0, i=0.0, n=16, time=0.0):
    return {"t": time, "current_a": i, "cell_v": np.full(n, v, float), "cell_t": np.full(n, t, float)}


# ---------------------------------------------------------------- plant model

def test_ocv_monotonic_and_clamped():
    s = np.linspace(0, 1, 101)
    assert np.all(np.diff(ocv(s)) > 0)
    assert ocv(-0.1) == ocv(0.0) and ocv(1.2) == ocv(1.0)


def test_coulomb_counting():
    cfg = PlantConfig(n_cells=2, capacity_spread=0.0)
    p = PackPlant(cfg, np.array([0.5, 0.5]))
    for _ in range(3600):
        p.step(10.0, 0.1, np.zeros(2), np.zeros(2))  # 10 A for 360 s = 1 Ah = 10 % of 10 Ah
    assert p.soc == pytest.approx([0.4, 0.4], abs=1e-9)


def test_ohmic_sag_on_current_step():
    cfg = PlantConfig(n_cells=1, r0_spread=0.0)
    p = PackPlant(cfg, np.array([0.5]))
    assert p.ocv()[0] - p.terminal_v(30.0)[0] == pytest.approx(30.0 * cfg.r0_ohm)


def test_thermal_steady_state():
    cfg = PlantConfig(n_cells=1)
    p = PackPlant(cfg, np.array([0.5]))
    for _ in range(40000):  # 4000 s, ten thermal time constants
        p.step(0.0, 0.1, np.array([10.0]), np.zeros(1))
    assert p.temp_c[0] == pytest.approx(cfg.t_ambient_c + 10.0 / cfg.h_w_per_k, abs=0.01)


# ---------------------------------------------------------------- BMS logic

def test_debounce_counts_samples():
    b = BMS(V2, 16)  # 0.5 s voltage debounce at 0.1 s steps = 5 samples
    for _ in range(4):
        assert b.step(frame(v=4.1), 0.1)["contactor_closed"]
    assert not b.step(frame(v=4.1), 0.1)["contactor_closed"]
    assert b.latched == {"OV"}


def test_v1_debounce_shorter_than_sample_period():
    b = BMS(V1, 16)  # 50 ms debounce < 100 ms sample: one sample trips
    assert not b.step(frame(v=4.1), 0.1)["contactor_closed"]


def test_ir_compensation_removes_load_sag():
    f = frame(v=1.95, i=30.0)  # 1.95 V under 30 A; 1.95 + 30 * 0.005 = 2.10 V compensated
    assert BMS(V1, 16).conditions(f)["UV"] is True
    assert BMS(V2, 16).conditions(f)["UV"] is False


def test_open_sense_wire_is_sensor_fault_not_uv():
    f = frame(); f["cell_v"][8] = 0.0
    c = BMS(V2, 16).conditions(f)
    assert c["SENSOR_V"] and not c["UV"]


def test_latch_reset_rules():
    b = BMS(V2, 16)
    for _ in range(10):
        b.step(frame(t=60.0), 0.1)
    assert b.latched == {"OT"}
    b.step(frame(t=47.0), 0.1, "reset")  # below OT but inside the 5 C hysteresis band
    assert not b.contactor_closed
    b.step(frame(t=30.0), 0.1, "reset")
    assert b.contactor_closed and not b.latched


def test_balancing_ignores_sensor_noise():
    rng = np.random.default_rng(0)
    b = BMS(V2, 16)
    for k in range(3000):
        f = frame(v=3.3, time=k * 0.1)
        f["cell_v"] = f["cell_v"] + 0.002 * rng.standard_normal(16)
        out = b.step(f, 0.1)
        if k > 100:
            assert not out["balance"].any()


# ---------------------------------------------------------------- DUT protocol

def test_protocol_roundtrip():
    f = frame(v=3.123, t=31.4, i=-12.5, time=12.3)
    g, cmd = D.decode_frame(D.encode_frame(f, "reset"), 16)
    assert cmd == "reset" and g["current_a"] == -12.5 and g["t"] == 12.3
    assert np.allclose(g["cell_v"], 3.123) and np.allclose(g["cell_t"], 31.4)
    out = {"contactor_closed": False, "faults": ["OV", "SENSOR_T"], "balance": np.eye(16, dtype=bool)[3]}
    back = D.decode_status(D.encode_status(out), 16)
    assert back["faults"] == ["OV", "SENSOR_T"] and not back["contactor_closed"]
    assert np.array_equal(back["balance"], out["balance"])


class LoopbackPort:
    """Stands in for a serial port with BMS firmware behind it: decodes frames and answers."""

    def __init__(self, cfg):
        self.dut = D.SimDUT(cfg, 16)
        self.reply = b""

    def write(self, data):
        f, cmd = D.decode_frame(data, 16)
        self.reply = D.encode_status(self.dut.step(f, 0.1, cmd))

    def readline(self):
        return self.reply


def test_serial_dut_matches_sim_dut():
    suite = json.loads(SUITE.read_text())
    case = next(c for c in suite["cases"] if c["id"] == "TC07")
    pc, sc = PlantConfig(**suite["plant"]), SensorConfig(**suite["sensors"])
    a = run_case(case, D.SimDUT(V2, 16), pc, sc)
    b = run_case(case, D.SerialDUT(LoopbackPort(V2), 16), pc, sc)
    assert np.array_equal(a["contactor"], b["contactor"])
    assert a["faults"][-1] == b["faults"][-1] == ("SENSOR_V",)


# ---------------------------------------------------------------- full suite

@pytest.fixture(scope="module")
def suite_results():
    return {name: {r["id"]: r["passed"] for r in run_suite(SUITE, cfg)[0]} for name, cfg in (("v1", V1), ("v2", V2))}


def test_v2_passes_every_case(suite_results):
    assert all(suite_results["v2"].values())


def test_v1_fails_only_the_two_known_cases(suite_results):
    assert {k for k, ok in suite_results["v1"].items() if not ok} == {"TC04", "TC10"}


def test_cli_exit_codes(tmp_path):
    assert main(["run", "--suite", str(SUITE), "--bms-config", str(ROOT / "configs" / "bms_v2.json"),
                 "--out", str(tmp_path / "a"), "--only", "TC05", "TC10"]) == 0
    assert main(["run", "--suite", str(SUITE), "--bms-config", str(ROOT / "configs" / "bms_v1_baseline.json"),
                 "--out", str(tmp_path / "b"), "--only", "TC10"]) == 1
    res = json.loads((tmp_path / "b" / "results.json").read_text())
    assert res["results"][0]["id"] == "TC10" and not res["results"][0]["passed"]
    assert (tmp_path / "b" / "TC10.png").exists() and "FAIL" in (tmp_path / "b" / "report.md").read_text()
