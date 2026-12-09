"""Device-under-test (DUT) interface.

The harness talks to the BMS only through `DeviceUnderTest.step(frame, dt, command)`.
`SimDUT` runs the Python BMS in-process. `SerialDUT` sends the same frames to BMS
firmware on a microcontroller over a serial link, so the same test suite can drive
real hardware in a hardware-in-the-loop (HIL) setup.

Line protocol (ASCII, one line per time step, integers only):
  host -> DUT : M,<t_ms>,<I_mA>,<v1_mV>,...,<vN_mV>,<T1_dC>,...,<TN_dC>,<cmd>\\n
                cmd is 0 (none) or 1 (reset); dC = tenths of a degree C
  DUT -> host : S,<contactor 0|1>,<fault_bits>,<balance_bits>\\n
                fault bit k = FAULTS[k] (OV, UV, OC, OT, SENSOR_V, SENSOR_T)

SerialDUT has been checked only against an in-memory loopback (tests/test_dut.py),
not against a physical microcontroller.
"""

from __future__ import annotations

import numpy as np

from .bms import BMS, FAULTS, BMSConfig


class DeviceUnderTest:
    def step(self, frame: dict, dt: float, command: str | None = None) -> dict:
        raise NotImplementedError


class SimDUT(DeviceUnderTest):
    def __init__(self, cfg: BMSConfig, n_cells: int):
        self.bms = BMS(cfg, n_cells)

    def step(self, frame, dt, command=None):
        return self.bms.step(frame, dt, command)


def encode_frame(frame: dict, command: str | None) -> bytes:
    parts = ["M", str(round(frame["t"] * 1000)), str(round(frame["current_a"] * 1000))]
    parts += [str(round(v * 1000)) for v in frame["cell_v"]]
    parts += [str(round(t * 10)) for t in frame["cell_t"]]
    parts.append("1" if command == "reset" else "0")
    return (",".join(parts) + "\n").encode("ascii")


def decode_frame(line: bytes, n_cells: int) -> tuple[dict, str | None]:
    p = line.decode("ascii").strip().split(",")
    if p[0] != "M" or len(p) != 4 + 2 * n_cells:
        raise ValueError(f"bad frame: {line!r}")
    x = [int(s) for s in p[1:]]
    frame = {"t": x[0] / 1000, "current_a": x[1] / 1000,
             "cell_v": np.array(x[2:2 + n_cells]) / 1000,
             "cell_t": np.array(x[2 + n_cells:2 + 2 * n_cells]) / 10}
    return frame, ("reset" if x[-1] == 1 else None)


def encode_status(out: dict) -> bytes:
    fbits = sum(1 << FAULTS.index(f) for f in out["faults"])
    bbits = sum(1 << k for k, b in enumerate(out["balance"]) if b)
    return f"S,{int(out['contactor_closed'])},{fbits},{bbits}\n".encode("ascii")


def decode_status(line: bytes, n_cells: int) -> dict:
    p = line.decode("ascii").strip().split(",")
    if p[0] != "S" or len(p) != 4:
        raise ValueError(f"bad status: {line!r}")
    fbits, bbits = int(p[2]), int(p[3])
    return {"contactor_closed": p[1] == "1",
            "faults": [f for k, f in enumerate(FAULTS) if fbits >> k & 1],
            "balance": np.array([(bbits >> k) & 1 == 1 for k in range(n_cells)])}


class SerialDUT(DeviceUnderTest):
    """Drive BMS firmware over a serial port. `port` is any object with write() and readline(),
    e.g. serial.Serial('/dev/ttyACM0', 115200, timeout=1) from pyserial."""

    def __init__(self, port, n_cells: int):
        self.port = port
        self.n = n_cells

    def step(self, frame, dt, command=None):
        self.port.write(encode_frame(frame, command))
        line = self.port.readline()
        if not line:
            raise TimeoutError("no response from DUT")
        return decode_status(line, self.n)
