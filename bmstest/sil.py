"""Run the protection suite against the C++ firmware instead of the Python BMS.

Software-in-the-loop (SIL): the Arduino firmware core is compiled for this computer and
driven through the same serial line protocol a real board uses (stdin/stdout pipe).
Hardware-in-the-loop: pass a serial port and the harness drives a flashed Arduino.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

from .bms import BMSConfig
from .dut import SerialDUT

FW = Path(__file__).resolve().parents[1] / "firmware"
HOST_BIN = FW / "host" / "bms_host"
HOST_KEYS = ("ov_v", "uv_v", "oc_discharge_a", "oc_charge_a", "ot_c", "ot_reset_hyst_c", "v_debounce_s",
             "i_debounce_s", "t_debounce_s", "sensor_debounce_s", "uv_ir_compensation", "r0_est_ohm",
             "v_plausible_min_v", "v_plausible_max_v", "t_plausible_min_c", "t_plausible_max_c",
             "bal_delta_v", "bal_min_v", "bal_max_abs_current_a", "bal_filter_tau_s")


def build_host(force: bool = False) -> Path:
    src = [FW / "host" / "bms_host.cpp", FW / "arduino_bms" / "bms_core.cpp"]
    if HOST_BIN.exists() and not force and HOST_BIN.stat().st_mtime > max(p.stat().st_mtime for p in src + [FW / "arduino_bms" / "bms_core.h"]):
        return HOST_BIN
    cxx = shutil.which("g++") or shutil.which("clang++") or shutil.which("c++")
    if not cxx:
        raise RuntimeError("no C++ compiler found (need g++ or clang++)")
    subprocess.run([cxx, "-O2", "-std=c++11", "-Wall", "-Wextra", "-Werror", f"-I{FW / 'arduino_bms'}",
                    *map(str, src), "-o", str(HOST_BIN)], check=True)
    return HOST_BIN


class ProcessPort:
    """A serial-port look-alike backed by the host-compiled firmware process."""

    def __init__(self, cfg: BMSConfig):
        d = cfg.to_dict()
        args = [f"{k}={int(d[k]) if isinstance(d[k], bool) else d[k]}" for k in HOST_KEYS]
        self.p = subprocess.Popen([str(build_host()), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        ready = self.p.stdout.readline()
        if ready.strip() != b"READY":
            raise RuntimeError(f"firmware did not start: {ready!r}")

    def write(self, data: bytes):
        self.p.stdin.write(data); self.p.stdin.flush()

    def readline(self) -> bytes:
        return self.p.stdout.readline()

    def close(self):
        self.p.stdin.close(); self.p.wait(timeout=5)


class FirmwareDUT(SerialDUT):
    def __init__(self, port, n_cells: int):
        super().__init__(port, n_cells)

    def close(self):
        if hasattr(self.port, "close"):
            self.port.close()


def sil_factory(cfg: BMSConfig, n_cells: int) -> FirmwareDUT:
    return FirmwareDUT(ProcessPort(cfg), n_cells)


def hardware_factory(port_name: str, baud: int = 115200):
    """Factory for a flashed Arduino. The firmware uses its built-in (v2) settings."""
    def make(cfg: BMSConfig, n_cells: int) -> FirmwareDUT:
        import serial  # pyserial, only needed for hardware runs
        s = serial.Serial(port_name, baud, timeout=2)
        time.sleep(2.0)  # the board resets when the port opens
        line = s.readline()
        if line.strip() != b"READY":
            raise RuntimeError(f"board did not send READY: {line!r}")
        return FirmwareDUT(s, n_cells)
    return make
