# High-voltage test report: hv_v1_baseline

- Generated: 2026-12-08T22:40:15
- Suite: `suites/hv_suite.json` (simulated ~1,200 V rack, illustrative parameters)
- Result: **4/6 test cases passed**

| Case | Test | Result | Measured | Failed checks |
|---|---|---|---|---|
| HV01 | Normal startup: precharge, then close main contactor | FAIL | precharge_time_s=0.466, inrush_a=63.1 | inrush at main+ close <= 30.0 A (63.1 A) |
| HV02 | Precharge into a shorted DC link (10 ohm) | PASS | detect_s=2.001 | - |
| HV03 | Insulation fault: HV+ to chassis drops to 50 kohm while running | PASS | detect_s=0.999 | - |
| HV04 | Insulation degraded to 300 kohm: warning only, keep running | PASS | - | - |
| HV05 | Normal shutdown: DC link discharged below 60 V | PASS | discharge_s=0.596 | - |
| HV06 | Welded main positive contactor detected at shutdown | FAIL | - | WELD_POS latched within 1.0 s (never) |

## Checks

### HV01: Normal startup: precharge, then close main contactor (FAIL)
- [x] no HV fault latched: none
- [x] main+ closed within 1.5 s of close command: 0.466 s
- [ ] inrush at main+ close <= 30.0 A: 63.1 A
- [x] precharge relay open at end: open
- [x] main contactors closed at end: closed

![HV01](HV01.png)

### HV02: Precharge into a shorted DC link (10 ohm) (PASS)
- [x] PRECHARGE_FAIL latched within 2.1 s: 2.001 s after close
- [x] main+ never closed: never closed
- [x] all contactors open at end: open

![HV02](HV02.png)

### HV03: Insulation fault: HV+ to chassis drops to 50 kohm while running (PASS)
- [x] ISO latched within 3.0 s: 0.999 s after fault_start
- [x] all contactors open at end: open

![HV03](HV03.png)

### HV04: Insulation degraded to 300 kohm: warning only, keep running (PASS)
- [x] no HV fault latched: none
- [x] main contactors closed at end: closed
- [x] insulation warning raised: True

![HV04](HV04.png)

### HV05: Normal shutdown: DC link discharged below 60 V (PASS)
- [x] no HV fault latched: none
- [x] all contactors open at end: open
- [x] DC link below 60.0 V within 5.0 s of open: 0.596 s

![HV05](HV05.png)

### HV06: Welded main positive contactor detected at shutdown (FAIL)
- [ ] WELD_POS latched within 1.0 s: never

![HV06](HV06.png)
