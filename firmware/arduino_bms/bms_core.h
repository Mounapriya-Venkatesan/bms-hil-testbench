// bms_core.h - BMS protection logic in portable C++ (no Arduino or OS dependencies).
// Port of bmstest/bms.py. Uses float throughout, as on an 8-bit AVR Arduino.
// The same files build for an Arduino (arduino_bms.ino) and for a desktop host
// (firmware/host/bms_host.cpp), so the logic can be tested in software-in-the-loop.
#pragma once
#include <stdint.h>
#include <stddef.h>

#define BMS_N_CELLS 16
#define BMS_LINE_MAX 256

enum BmsFault { F_OV = 0, F_UV, F_OC, F_OT, F_SENSOR_V, F_SENSOR_T, F_COUNT };

struct BmsConfig {
  float ov_v, uv_v, oc_discharge_a, oc_charge_a, ot_c, ot_reset_hyst_c;
  float v_debounce_s, i_debounce_s, t_debounce_s, sensor_debounce_s;
  bool uv_ir_compensation;
  float r0_est_ohm;
  float v_plausible_min_v, v_plausible_max_v, t_plausible_min_c, t_plausible_max_c;
  float bal_delta_v, bal_min_v, bal_max_abs_current_a, bal_filter_tau_s;
  float nominal_dt_s;
};

struct BmsFrame {
  int32_t t_ms;
  int32_t current_ma;
  int16_t cell_mv[BMS_N_CELLS];
  int16_t cell_dc[BMS_N_CELLS];  // tenths of a degree C
  bool reset;
};

struct BmsOutput {
  bool contactor_closed;
  uint8_t fault_bits;
  uint16_t balance_bits;
};

struct BmsState {
  float timers[F_COUNT];
  uint8_t latched;
  float v_filt[BMS_N_CELLS];
  bool have_filt;
  int32_t last_t_ms;
  bool have_t;
};

void bms_default_config(BmsConfig* c);  // the v2 settings
void bms_init(BmsState* s);
BmsOutput bms_step(BmsState* s, const BmsConfig* c, const BmsFrame* f);

// Line protocol shared with bmstest/dut.py
bool bms_parse_frame(const char* line, BmsFrame* f);
size_t bms_format_status(const BmsOutput* o, char* buf, size_t len);
