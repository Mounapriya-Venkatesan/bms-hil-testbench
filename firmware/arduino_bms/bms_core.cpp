// bms_core.cpp - see bms_core.h
#include "bms_core.h"
#include <stdlib.h>
#include <stdio.h>

void bms_default_config(BmsConfig* c) {
  c->ov_v = 4.00f; c->uv_v = 2.00f; c->oc_discharge_a = 40.0f; c->oc_charge_a = 20.0f;
  c->ot_c = 50.0f; c->ot_reset_hyst_c = 5.0f;
  c->v_debounce_s = 0.5f; c->i_debounce_s = 0.1f; c->t_debounce_s = 1.0f; c->sensor_debounce_s = 0.5f;
  c->uv_ir_compensation = true; c->r0_est_ohm = 0.005f;
  c->v_plausible_min_v = 0.5f; c->v_plausible_max_v = 5.0f;
  c->t_plausible_min_c = -40.0f; c->t_plausible_max_c = 125.0f;
  c->bal_delta_v = 0.010f; c->bal_min_v = 3.0f; c->bal_max_abs_current_a = 1.0f; c->bal_filter_tau_s = 5.0f;
  c->nominal_dt_s = 0.1f;
}

void bms_init(BmsState* s) {
  for (int k = 0; k < F_COUNT; k++) s->timers[k] = 0.0f;
  s->latched = 0;
  s->have_filt = false;
  s->have_t = false;
  s->last_t_ms = 0;
}

static float debounce_for(const BmsConfig* c, int f) {
  switch (f) {
    case F_OV: case F_UV: return c->v_debounce_s;
    case F_OC: return c->i_debounce_s;
    case F_OT: return c->t_debounce_s;
    default: return c->sensor_debounce_s;
  }
}

BmsOutput bms_step(BmsState* s, const BmsConfig* c, const BmsFrame* f) {
  float dt = c->nominal_dt_s;
  if (s->have_t && f->t_ms > s->last_t_ms) dt = (f->t_ms - s->last_t_ms) * 0.001f;
  s->last_t_ms = f->t_ms; s->have_t = true;

  const float i = f->current_ma * 0.001f;
  float v[BMS_N_CELLS], t[BMS_N_CELLS];
  bool v_ok[BMS_N_CELLS], t_ok[BMS_N_CELLS];
  bool cond[F_COUNT] = {false, false, false, false, false, false};
  const float i_dis = i > 0.0f ? i : 0.0f;
  for (int k = 0; k < BMS_N_CELLS; k++) {
    v[k] = f->cell_mv[k] * 0.001f;
    t[k] = f->cell_dc[k] * 0.1f;
    v_ok[k] = v[k] >= c->v_plausible_min_v && v[k] <= c->v_plausible_max_v;
    t_ok[k] = t[k] >= c->t_plausible_min_c && t[k] <= c->t_plausible_max_c;
    const float v_uv = c->uv_ir_compensation ? v[k] + i_dis * c->r0_est_ohm : v[k];
    if (v_ok[k] && v[k] > c->ov_v) cond[F_OV] = true;
    if (v_ok[k] && v_uv < c->uv_v) cond[F_UV] = true;
    if (t_ok[k] && t[k] > c->ot_c) cond[F_OT] = true;
    if (!v_ok[k]) cond[F_SENSOR_V] = true;
    if (!t_ok[k]) cond[F_SENSOR_T] = true;
  }
  cond[F_OC] = i > c->oc_discharge_a || i < -c->oc_charge_a;

  for (int k = 0; k < F_COUNT; k++) {
    s->timers[k] = cond[k] ? s->timers[k] + dt : 0.0f;
    if (s->timers[k] >= debounce_for(c, k) - 1e-4f) s->latched |= (uint8_t)(1u << k);
  }

  if (f->reset) {
    bool any = false, hot = false;
    for (int k = 0; k < F_COUNT; k++) any = any || cond[k];
    for (int k = 0; k < BMS_N_CELLS; k++) hot = hot || (t[k] > c->ot_c - c->ot_reset_hyst_c);
    if (!any && !hot) s->latched = 0;
  }

  // passive balancing on low-pass-filtered voltages
  float a = dt / c->bal_filter_tau_s; if (a > 1.0f) a = 1.0f;
  for (int k = 0; k < BMS_N_CELLS; k++)
    s->v_filt[k] = s->have_filt ? s->v_filt[k] + a * (v[k] - s->v_filt[k]) : v[k];
  s->have_filt = true;

  BmsOutput o;
  o.contactor_closed = (s->latched == 0);
  o.fault_bits = s->latched;
  o.balance_bits = 0;
  const float i_abs = i < 0.0f ? -i : i;
  if (s->latched == 0 && i_abs < c->bal_max_abs_current_a) {
    bool found = false; float vmin = 0.0f;
    for (int k = 0; k < BMS_N_CELLS; k++)
      if (v_ok[k] && (!found || s->v_filt[k] < vmin)) { vmin = s->v_filt[k]; found = true; }
    if (found)
      for (int k = 0; k < BMS_N_CELLS; k++)
        if (v_ok[k] && s->v_filt[k] - vmin > c->bal_delta_v && s->v_filt[k] > c->bal_min_v)
          o.balance_bits |= (uint16_t)(1u << k);
  }
  return o;
}

// "M,<t_ms>,<I_mA>,<v1_mV>..<vN_mV>,<T1_dC>..<TN_dC>,<cmd>"
bool bms_parse_frame(const char* line, BmsFrame* f) {
  if (line[0] != 'M' || line[1] != ',') return false;
  const char* p = line + 2;
  char* end;
  long vals[2 + 2 * BMS_N_CELLS + 1];
  const int n = 2 + 2 * BMS_N_CELLS + 1;
  for (int k = 0; k < n; k++) {
    vals[k] = strtol(p, &end, 10);
    if (end == p) return false;
    p = end;
    if (k < n - 1) { if (*p != ',') return false; p++; }
  }
  while (*p == '\r' || *p == '\n' || *p == ' ') p++;
  if (*p != '\0') return false;
  f->t_ms = (int32_t)vals[0];
  f->current_ma = (int32_t)vals[1];
  for (int k = 0; k < BMS_N_CELLS; k++) {
    f->cell_mv[k] = (int16_t)vals[2 + k];
    f->cell_dc[k] = (int16_t)vals[2 + BMS_N_CELLS + k];
  }
  f->reset = vals[n - 1] == 1;
  return true;
}

size_t bms_format_status(const BmsOutput* o, char* buf, size_t len) {
  int w = snprintf(buf, len, "S,%d,%u,%u\n", o->contactor_closed ? 1 : 0,
                   (unsigned)o->fault_bits, (unsigned)o->balance_bits);
  return w < 0 ? 0 : (size_t)w;
}
