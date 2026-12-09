import math
from pathlib import Path

import pytest

from bmstest.__main__ import main
from bmstest.hv import HVConfig, HVController, HVPlant, HVPlantConfig, run_hv_suite

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "suites" / "hv_suite.json"
HV1 = HVConfig.load(ROOT / "configs" / "hv_v1_baseline.json")
HV2 = HVConfig.load(ROOT / "configs" / "hv_v2.json")


def test_precharge_matches_rc_charging():
    pc = HVPlantConfig()
    p = HVPlant(pc)
    closed = {"main_pos": False, "main_neg": True, "pre": True, "discharge": False}
    r = p.r_pack + pc.r_contact_ohm + pc.r_precharge_ohm
    tau = r * pc.c_link_f
    for _ in range(int(round(tau / 0.001))):
        p.step(closed, 0.001, None)
    # one time constant: 63.2 % (bleed resistor changes this by well under 0.5 %)
    assert p.v_link / p.v_oc == pytest.approx(1 - math.exp(-1), abs=0.005)


def test_inrush_equals_voltage_gap_over_path_resistance():
    pc = HVPlantConfig()
    p = HVPlant(pc)
    p.v_link = 0.9 * p.v_oc
    i = p.step({"main_pos": True, "main_neg": True, "pre": False, "discharge": False}, 0.001, None)
    assert i == pytest.approx(0.1 * p.v_oc / (p.r_pack + pc.r_contact_ohm))


def test_isolation_thresholds_scale_with_voltage():
    c = HVController(HV2)
    c.state = "CLOSED"
    m = {"t": 0.0, "v_pack": 1000.0, "v_link": 1000.0, "r_iso": 300e3}  # warn below 500 kohm, trip below 100 kohm
    out = c.step(m, 0.001, None)
    assert out["iso_warning"] and not out["faults"]


def test_no_close_while_fault_latched():
    c = HVController(HV2)
    c.faults.add("ISO")
    out = c.step({"t": 0.0, "v_pack": 1190.0, "v_link": 0.0, "r_iso": 1e7}, 0.001, "close")
    assert not (out["main_neg"] or out["pre"] or out["main_pos"])


@pytest.fixture(scope="module")
def hv_results():
    return {n: {r["id"]: r for r in run_hv_suite(SUITE, c)[0]} for n, c in (("v1", HV1), ("v2", HV2))}


def test_hv_v2_passes_every_case(hv_results):
    assert all(r["passed"] for r in hv_results["v2"].values())


def test_hv_v1_fails_inrush_and_weld(hv_results):
    assert {k for k, r in hv_results["v1"].items() if not r["passed"]} == {"HV01", "HV06"}
    assert hv_results["v1"]["HV01"]["metrics"]["inrush_a"] > 30 > hv_results["v2"]["HV01"]["metrics"]["inrush_a"]


def test_hv_cli(tmp_path):
    assert main(["hv", "--suite", str(SUITE), "--hv-config", str(ROOT / "configs" / "hv_v1_baseline.json"),
                 "--out", str(tmp_path), "--only", "HV06"]) == 1
    assert (tmp_path / "HV06.png").exists()
