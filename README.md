# bms-hil-testbench

A closed-loop functional test bench for a battery management system (BMS), written in
Python, with three parts:

1. **Cell-level protection suite** (11 cases): overvoltage, undervoltage, overcurrent,
   overtemperature, sensor faults, balancing and fault latching on a 16-cell pack.
2. **High-voltage pack-level suite** (6 cases): precharge, insulation monitoring and welded
   contactor detection on a ~1,200 V rack.
3. **Arduino C++ firmware** for the BMS logic, tested software-in-the-loop against the
   same 11 cases, and compiled for an Arduino Uno (ATmega328P).

In the cell-level suite, a simulated 16-cell battery pack runs in a loop with the BMS
written in Python. A simulated 16-cell battery pack runs in a loop with the BMS under test at a
fixed 100 ms step. The bench injects faults, and the BMS's response is checked against
pass/fail criteria. The bench writes a test report, JSON results, and plots.

The BMS is reached only through a small device-under-test (DUT) interface. The same test
suite can therefore drive BMS firmware on a microcontroller over a serial link, which is
the usual step toward hardware-in-the-loop (HIL) testing.

> **Simulation notice.** The pack, cells, and sensors are models. Cell parameters are
> **illustrative values for a generic sodium-ion cell** (10 Ah, 1.5-3.95 V). They are
> not specifications for any real cell, pack, or company product. The firmware has been
> compiled and run on a desktop computer (software-in-the-loop) and compiled for an Arduino
> Uno's chip, but **not yet flashed to or run on a physical board**.

## What is modeled

| Block | Model |
|---|---|
| Cell | Open-circuit voltage (OCV) vs. state of charge (SOC) lookup, series resistance R0, one RC pair (equivalent circuit model), coulomb counting |
| Thermal | Lumped per cell: I²R and RC losses + injected heat, convection to 25 °C ambient |
| Pack | 16 cells in series with 1 % capacity and 5 % resistance cell-to-cell spread |
| Sensors | Cell voltage noise (2 mV) and 1 mV quantization, temperature noise (0.2 °C), current noise (50 mA); injectable faults |
| BMS (DUT) | Overvoltage (OV), undervoltage (UV), overcurrent (OC), overtemperature (OT), sensor plausibility (SENSOR_V, SENSOR_T); debounce, main contactor, fault latching with reset rules, passive balancing on filtered voltages |
| Closed loop | When the BMS opens the contactor, pack current drops to zero |

## Test suite (`suites/protection_suite.json`)

| Case | Stimulus | Pass criteria |
|---|---|---|
| TC01 | 0.5C discharge then charge | No fault, contactor stays closed |
| TC02 | 1C charge past full | OV trips; true cell voltage no more than 10 mV past limit at trip |
| TC03 | 1C discharge into empty | UV trips; true OCV no more than 10 mV past limit at trip |
| TC04 | Six 30 A (3C), 2 s pulses near empty | No nuisance UV trip |
| TC05 | 60 A discharge step | OC trips within 0.5 s |
| TC06 | 15 W internal heat in cell 7 | OT trips; true temperature no more than 0.5 °C past limit |
| TC07 | Cell 9 voltage-sense wire opens under load | SENSOR_V within 1 s, and not misreported as UV |
| TC08 | Cell 4 thermistor opens | SENSOR_T within 1 s, nothing else |
| TC09 | Cell 3 starts 3 % SOC high, pack at rest | Balancing on cell 3 only; OCV spread down at least 50 % in 1 h |
| TC10 | One 4.2 V sample on cell 5 sense line | No trip |
| TC11 | Overheat, then reset at 800 s (still hot) and 1500 s (cool) | OT trips; first reset rejected; contactor closes only after the second |

Slowly rising hazards (OV, UV, OT) are judged by how far the **true** plant value had gone
past the limit when the contactor opened. Step hazards (OC, sensor faults) are judged by
response time. If the BMS trips before the plant reaches the hazard, that counts as a pass,
because the BMS erred on the safe side.

## Recorded results, cell-level suite (Python 3.13, seeds fixed in the suite)

| Case | v1 baseline | v2 revised | Measured (v2) |
|---|---|---|---|
| TC01 nominal | PASS | PASS | |
| TC02 overcharge | PASS | PASS | trip 1.3 s after true crossing; 1.5 mV past limit |
| TC03 overdischarge | PASS | PASS | tripped before true OCV reached limit |
| TC04 pulse load | **FAIL**: UV trip on 2nd pulse (20.5 s) | PASS | |
| TC05 overcurrent | PASS | PASS | opened on first 100 ms sample |
| TC06 overtemperature | PASS | PASS | 0.06 °C past limit at trip |
| TC07 open sense wire | PASS | PASS | 0.4 s |
| TC08 open thermistor | PASS | PASS | 0.4 s |
| TC09 balancing | PASS | PASS | OCV spread 39.0 → 13.1 mV in 1 h |
| TC10 sensor glitch | **FAIL**: OV trip at 10.0 s | PASS | |
| TC11 fault latch | PASS | PASS | 0.33 °C past limit; reset rules held |
| **Total** | **9/11** | **11/11** | |

Full reports with one plot per case: `reports/v1_baseline/report.md` and `reports/v2/report.md`.

### What the failures showed, and the fix

- **TC10, single-sample glitch.** v1 used a 50 ms voltage debounce, but cell voltages are
  sampled every 100 ms. A debounce shorter than the sample period does nothing, so one bad
  sample opened the contactor. v2 uses 500 ms (5 consecutive samples).
- **TC04, nuisance undervoltage trip.** At low charge, a 30 A pulse pulls the cell's
  terminal voltage about 150 mV below its OCV through the cell's internal resistance. v1
  compared the raw terminal voltage with the 2.00 V limit and tripped on the second pulse,
  although the cell still held charge. v2 adds `I × R0_est` back (IR compensation) before
  the undervoltage compare. TC03 confirms v2 still trips on a real overdischarge.

### Test-design corrections made during development

- The first version of TC04 started at 4.5 % SOC. Its pulses drained the cells to within
  about 15 mV of the true limit, so a trip there was correct and the test was wrong. It now
  starts at 5 % SOC and ends about 60 mV above the limit.
- OV, UV and OT were first judged by response time. With 2 mV and 0.2 °C sensor noise on
  signals rising about 1 mV/s or 0.01 °C/s, the debounce counter keeps resetting, so time
  to trip is set by noise rather than by the BMS. Those cases are now judged by how far the
  true value got past the limit.

## High-voltage suite (`suites/hv_suite.json`)

A rack of 384 series cells (about 1,190 V open-circuit at 50 % charge, 1.9 ohm internal
resistance) connects to an inverter's 2 mF DC-link capacitor through three contactors:
main negative, main positive, and a precharge relay with a 100 ohm resistor. The model
runs at 1 ms steps and includes a passive bleed resistor, the inverter's active discharge,
insulation resistance from each HV rail to chassis, and an insulation monitoring device
(IMD) that updates once per second. `bmstest/hv.py` holds the plant and the controller
under test (the BMS's contactor and HV-safety state machine).

| Case | Stimulus | Pass criteria |
|---|---|---|
| HV01 | Normal startup | Main+ closed within 1.5 s; inrush at main+ close <= 30 A; precharge relay opened |
| HV02 | DC link shorted by 10 ohm | PRECHARGE_FAIL by the 2 s timeout; main+ never closes; all contactors open |
| HV03 | HV+ insulation drops to 50 kohm | ISO fault within 3 s; contactors open (trip below 100 ohm/V) |
| HV04 | HV- insulation drops to 300 kohm | Warning only (below 500 ohm/V); keep running |
| HV05 | Normal shutdown | DC link below 60 V within 5 s; no faults |
| HV06 | Main+ welded at shutdown | WELD_POS fault within 1 s of the open command |

| Case | v1 baseline | v2 revised | Measured (v2) |
|---|---|---|---|
| HV01 startup | **FAIL**: 63.1 A inrush | PASS | precharge 0.708 s; inrush 19.7 A |
| HV02 shorted link | PASS | PASS | fault at 2.001 s |
| HV03 insulation fault | PASS | PASS | trip 0.999 s after fault |
| HV04 insulation warning | PASS | PASS | |
| HV05 shutdown | PASS | PASS | link below 60 V in 0.596 s |
| HV06 welded contactor | **FAIL**: not detected | PASS | detected 0.5 s after open command |
| **Total** | **4/6** | **6/6** | |

- **HV01, inrush.** v1 closed main+ when the DC link reached 90 % of pack voltage. The
  remaining 119 V across the pack's 1.9 ohm drove a 63 A inrush through main+. v2 waits
  for 97 %, which cuts the inrush to 19.7 A for 0.24 s more precharge time.
- **HV06, welded contactor.** v1 opened both main contactors together at shutdown. If main+
  is welded, opening main- still breaks the circuit, so nothing looks wrong, but the next
  startup would bypass the precharge resistor. v2 opens main+ first, keeps main- closed,
  requests active discharge, and checks 0.5 s later that the DC link has fallen below half
  of pack voltage. If it has not, main+ is welded.

Reports: `reports/hv_v1_baseline/report.md`, `reports/hv_v2/report.md`.

## Arduino firmware (`firmware/`)

`firmware/arduino_bms/bms_core.cpp` ports the Python BMS logic to portable C++ using
32-bit floats, as on an 8-bit AVR. `arduino_bms.ino` wraps it in the serial line protocol
from `bmstest/dut.py`, and `firmware/host/bms_host.cpp` runs the same core on a desktop,
reading frames on stdin and answering on stdout.

What has been verified, and how:

| Check | Result |
|---|---|
| Software-in-the-loop, 11-case suite, v2 settings | 11/11 pass (`reports/firmware_sil_v2/report.md`) |
| Software-in-the-loop, v1 settings | Same 2 failures as the Python model (TC04, TC10) |
| Step-by-step match with the Python BMS (both fed identically rounded protocol frames) | Same contactor decision at every 100 ms step of all 11 cases, both configurations |
| Malformed frames | Rejected with `E,parse` |
| Compile for Arduino Uno (ATmega328P), `-Wall -Wextra -Werror` | 7,364 bytes program memory (22.5 %), 381 bytes RAM (18.6 %), core logic only |

The protocol sends temperatures in 0.1 °C steps. That is why TC11 trips at +6.6 s through
the firmware path (0.41 °C past the limit, still inside the 0.5 °C criterion) compared with
+5.2 s for the in-process Python BMS, which sees unrounded values. The Python BMS gives the
same +6.6 s when fed the same rounded frames.

**To run on a real board** (not yet done): open `firmware/arduino_bms/arduino_bms.ino` in
the Arduino IDE, upload it to an Uno or Nano, `pip install pyserial`, then run
`python -m bmstest sil --port /dev/ttyACM0 --bms-config configs/bms_v2.json --out reports/hil`
(Windows: `--port COM3`). The board uses its built-in v2 settings. At 115200 baud a frame
takes about 15 ms each way, so this is not a real-time HIL rig: the loop runs as fast as
the board answers.

## Setup and run

```bash
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pytest -q                                   # 25 tests, about 40 s (needs g++ for the firmware tests)
python -m bmstest run --bms-config configs/bms_v2.json --out reports/v2
python -m bmstest run --bms-config configs/bms_v1_baseline.json --out reports/v1_baseline
python -m bmstest run --bms-config configs/bms_v2.json --out /tmp/r --only TC04 TC10
python -m bmstest hv --hv-config configs/hv_v2.json --out reports/hv_v2
python -m bmstest sil --bms-config configs/bms_v2.json --out reports/firmware_sil_v2   # builds the C++ host firmware
sh firmware/avr_check/build.sh                         # optional: needs gcc-avr and avr-libc
```

The command exits with code 1 if any case fails, so it can gate a CI pipeline.

## Code layout

- `bmstest/plant.py`: cell, pack, thermal and sensor models; fault injection on sensors.
- `bmstest/bms.py`: BMS protection logic and configuration (the DUT in simulation).
- `bmstest/dut.py`: DUT interface, in-process `SimDUT`, and `SerialDUT` with an ASCII line
  protocol for firmware on a microcontroller.
- `bmstest/harness.py`: closed-loop runner, ground-truth hazard timing, pass/fail evaluation.
- `bmstest/report.py`: Markdown report, JSON results, plots.
- `bmstest/hv.py`: high-voltage plant (contactors, precharge, DC link, insulation, IMD) and controller.
- `bmstest/sil.py`: builds the host firmware and drives it, or a board over pyserial.
- `firmware/`: Arduino sketch, portable C++ BMS core, desktop host wrapper, AVR size check.
- `tests/test_hv.py`: precharge RC charging, inrush, insulation thresholds, HV suite results.
- `tests/test_firmware.py`: firmware vs. Python step-by-step match, malformed-frame handling.
- `tests/test_bmstest.py`: model checks (coulomb counting, ohmic sag, thermal steady state),
  BMS logic (debounce, IR compensation, latch and reset, balancing noise immunity),
  protocol round trip, serial-path loopback equivalence, full-suite results, CLI exit codes.

## Moving toward hardware in the loop

The harness reaches the BMS only through `DeviceUnderTest.step()`. `SimDUT` runs the Python
BMS in-process; `SerialDUT` sends each frame over a serial line protocol (documented in
`bmstest/dut.py`) and reads back contactor state, fault bits and balancing bits. The
Arduino firmware in `firmware/` speaks that protocol, so the same suite runs against the
Python model, the host-compiled firmware, or a flashed board (see "To run on a real board").

## Limitations

- Single RC cell model with a temperature-independent OCV and resistance; no aging.
- The HV model treats the inverter as a capacitor with bleed and active discharge; no
  switching or load current. The IMD reports the lower of the two rail resistances.
- Weld detection covers main+ only.
- Thresholds and timings are illustrative, not from a standard or a product specification.
