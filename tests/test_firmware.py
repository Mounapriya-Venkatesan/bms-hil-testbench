"""Software-in-the-loop: the C++ firmware core, compiled for this computer, must match the Python BMS."""
import shutil
from pathlib import Path

import pytest

from bmstest import dut as D
from bmstest.bms import BMSConfig
from bmstest.harness import run_suite

pytestmark = pytest.mark.skipif(not (shutil.which("g++") or shutil.which("clang++")), reason="no C++ compiler")

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "suites" / "protection_suite.json"


def test_firmware_rejects_malformed_frames():
    from bmstest.sil import ProcessPort
    p = ProcessPort(BMSConfig.load(ROOT / "configs" / "bms_v2.json"))
    try:
        for bad in (b"X,1,2\n", b"M,1,2,3\n", b"M," + b"1," * 40 + b"\n"):
            p.write(bad)
            assert p.readline().strip() == b"E,parse"
    finally:
        p.close()


class PythonOverProtocol:
    """The Python BMS behind the same line protocol, so both sides see identically rounded inputs."""

    def __init__(self, cfg, n):
        self.d, self.n, self.reply = D.SimDUT(cfg, n), n, b""

    def write(self, data):
        f, cmd = D.decode_frame(data, self.n)
        self.reply = D.encode_status(self.d.step(f, 0.1, cmd))

    def readline(self):
        return self.reply


@pytest.mark.parametrize("cfg_name", ["bms_v1_baseline", "bms_v2"])
def test_firmware_matches_python_case_by_case(cfg_name):
    from bmstest.sil import sil_factory
    cfg = BMSConfig.load(ROOT / "configs" / f"{cfg_name}.json")
    fw, fw_logs = run_suite(SUITE, cfg, dut_factory=sil_factory)
    py, py_logs = run_suite(SUITE, cfg, dut_factory=lambda c, n: D.SerialDUT(PythonOverProtocol(c, n), n))
    assert [r["passed"] for r in fw] == [r["passed"] for r in py]
    for cid in fw_logs:  # identical contactor decisions at every 100 ms step
        assert (fw_logs[cid]["contactor"] == py_logs[cid]["contactor"]).all(), cid
