# BMS functional test report: v1_baseline

- Generated: 2026-12-08T22:22:03
- Suite: `suites/protection_suite.json` (simulated plant, illustrative sodium-ion cell parameters)
- Result: **9/11 test cases passed**

| Case | Test | Result | Response (s) | Failed checks |
|---|---|---|---|---|
| TC01 | Nominal discharge and charge, no faults | PASS | - | - |
| TC02 | Overcharge: 1C charge past full | PASS | - | - |
| TC03 | Overdischarge: 1C discharge into empty | PASS | - | - |
| TC04 | 3C pulse load at low charge: no nuisance undervoltage trip | FAIL | - | no fault latched (UV); contactor closed for whole run (opened at 20.5 s) |
| TC05 | Discharge overcurrent: 60 A step | PASS | 0.0 | - |
| TC06 | Overtemperature: 15 W internal heating in cell 7 | PASS | 4.7 | - |
| TC07 | Open voltage-sense wire on cell 9 under load | PASS | 0.4 | - |
| TC08 | Open thermistor on cell 4 | PASS | 0.4 | - |
| TC09 | Cell imbalance: cell 3 starts 3% SOC high, pack at rest | PASS | - | - |
| TC10 | Single-sample 4.2 V glitch on cell 5 sense line: no trip | FAIL | - | no fault latched (OV); contactor closed for whole run (opened at 10.0 s) |
| TC11 | Fault latch: overtemperature stays latched until a valid reset | PASS | 5.2 | - |

## Checks

### TC01: Nominal discharge and charge, no faults (PASS)
- [x] no fault latched: none
- [x] contactor closed for whole run: closed

![TC01](TC01.png)

### TC02: Overcharge: 1C charge past full (PASS)
- [x] OV fault latched: OV
- [x] contactor opened: at 324.2 s
- [x] tripped before hazard reached in plant: hazard never reached

![TC02](TC02.png)

### TC03: Overdischarge: 1C discharge into empty (PASS)
- [x] UV fault latched: UV
- [x] contactor opened: at 136.1 s
- [x] tripped before hazard reached in plant: hazard never reached

![TC03](TC03.png)

### TC04: 3C pulse load at low charge: no nuisance undervoltage trip (FAIL)
- [ ] no fault latched: UV
- [ ] contactor closed for whole run: opened at 20.5 s

![TC04](TC04.png)

### TC05: Discharge overcurrent: 60 A step (PASS)
- [x] OC fault latched: OC
- [x] contactor opened: at 5.0 s
- [x] contactor opened within 0.5 s of hazard: +0.00 s

![TC05](TC05.png)

### TC06: Overtemperature: 15 W internal heating in cell 7 (PASS)
- [x] OT fault latched: OT
- [x] contactor opened: at 731.4 s
- [x] true value past limit by <= 0.5 at trip: +0.0595

![TC06](TC06.png)

### TC07: Open voltage-sense wire on cell 9 under load (PASS)
- [x] SENSOR_V fault latched: SENSOR_V
- [x] contactor opened: at 5.4 s
- [x] contactor opened within 1.0 s of hazard: +0.40 s
- [x] no other faults latched: none

![TC07](TC07.png)

### TC08: Open thermistor on cell 4 (PASS)
- [x] SENSOR_T fault latched: SENSOR_T
- [x] contactor opened: at 5.4 s
- [x] contactor opened within 1.0 s of hazard: +0.40 s
- [x] no other faults latched: none

![TC08](TC08.png)

### TC09: Cell imbalance: cell 3 starts 3% SOC high, pack at rest (PASS)
- [x] balancing only on 3: cells 3
- [x] cell OCV spread reduced by >= 50%: 39.0 -> 13.1 mV (66%)

![TC09](TC09.png)

### TC10: Single-sample 4.2 V glitch on cell 5 sense line: no trip (FAIL)
- [ ] no fault latched: OV
- [ ] contactor closed for whole run: opened at 10.0 s

![TC10](TC10.png)

### TC11: Fault latch: overtemperature stays latched until a valid reset (PASS)
- [x] OT fault latched: OT
- [x] contactor opened: at 292.5 s
- [x] true value past limit by <= 0.5 at trip: +0.3276
- [x] stays open through rejected reset at 800 s: ok
- [x] closes after reset at 1500 s: ok

![TC11](TC11.png)
