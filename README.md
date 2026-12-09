# bms-hil-testbench

A closed-loop functional test bench for a battery management system (BMS), written in
Python. A simulated 16-cell battery pack runs in a loop with the BMS under test at a
fixed 100 ms step. The bench injects faults, and the BMS's response is checked against
pass/fail criteria. The bench writes a test report, JSON results, and plots.

The BMS is reached only through a small device-under-test (DUT) interface. The same test
suite can therefore drive BMS firmware on a microcontroller over a serial link, which is
the usual step toward hardware-in-the-loop (HIL) testing.

> **Simulation notice.** The pack, cells, and sensors are models. Cell parameters are
> **illustrative values for a generic sodium-ion cell** (10 Ah, 1.5-3.95 V). They are
> not specifications for any real cell, pack, or company product. The serial path has been
> checked against an in-memory loopback only, not against a physical microcontroller.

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

## Recorded results (Python 3.13, seeds fixed in the suite)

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

## Setup and run

```bash
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pytest -q                                   # 15 tests, about 8 s
python -m bmstest run --bms-config configs/bms_v2.json --out reports/v2
python -m bmstest run --bms-config configs/bms_v1_baseline.json --out reports/v1_baseline
python -m bmstest run --bms-config configs/bms_v2.json --out /tmp/r --only TC04 TC10
```

The command exits with code 1 if any case fails, so it can gate a CI pipeline.

## Code layout

- `bmstest/plant.py`: cell, pack, thermal and sensor models; fault injection on sensors.
- `bmstest/bms.py`: BMS protection logic and configuration (the DUT in simulation).
- `bmstest/dut.py`: DUT interface, in-process `SimDUT`, and `SerialDUT` with an ASCII line
  protocol for firmware on a microcontroller.
- `bmstest/harness.py`: closed-loop runner, ground-truth hazard timing, pass/fail evaluation.
- `bmstest/report.py`: Markdown report, JSON results, plots.
- `tests/test_bmstest.py`: model checks (coulomb counting, ohmic sag, thermal steady state),
  BMS logic (debounce, IR compensation, latch and reset, balancing noise immunity),
  protocol round trip, serial-path loopback equivalence, full-suite results, CLI exit codes.

## Moving toward hardware in the loop

`SerialDUT` sends each measurement frame to the device and reads back contactor state,
fault bits and balancing bits (protocol in `bmstest/dut.py`). To run against a
microcontroller, implement that protocol in its firmware, open the port with pyserial
(`serial.Serial(port, 115200, timeout=1)`), and pass `SerialDUT(port, 16)` to `run_case`.
This is not real-time HIL: the loop runs as fast as the link answers, and timing on real
hardware would need a real-time simulator.

## Limitations

- Single RC cell model with a temperature-independent OCV and resistance; no aging.
- No high-voltage isolation monitoring, precharge, contactor welding, or inverter model.
- Thresholds and timings are illustrative, not from a standard or a product specification.
