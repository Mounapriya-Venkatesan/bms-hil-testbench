// bms_host.cpp - runs the Arduino BMS core on a desktop for software-in-the-loop (SIL) tests.
// Reads protocol frames on stdin and writes status lines on stdout, exactly like the board
// does over serial. Config overrides come as key=value arguments, e.g.
//   bms_host v_debounce_s=0.05 uv_ir_compensation=0
// Build: g++ -O2 -std=c++11 -Wall -Wextra -I../arduino_bms bms_host.cpp ../arduino_bms/bms_core.cpp -o bms_host
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "bms_core.h"

struct Field { const char* name; float* f; bool* b; };

int main(int argc, char** argv) {
  BmsConfig c;
  bms_default_config(&c);
  Field fields[] = {
    {"ov_v", &c.ov_v, 0}, {"uv_v", &c.uv_v, 0}, {"oc_discharge_a", &c.oc_discharge_a, 0},
    {"oc_charge_a", &c.oc_charge_a, 0}, {"ot_c", &c.ot_c, 0}, {"ot_reset_hyst_c", &c.ot_reset_hyst_c, 0},
    {"v_debounce_s", &c.v_debounce_s, 0}, {"i_debounce_s", &c.i_debounce_s, 0},
    {"t_debounce_s", &c.t_debounce_s, 0}, {"sensor_debounce_s", &c.sensor_debounce_s, 0},
    {"uv_ir_compensation", 0, &c.uv_ir_compensation}, {"r0_est_ohm", &c.r0_est_ohm, 0},
    {"v_plausible_min_v", &c.v_plausible_min_v, 0}, {"v_plausible_max_v", &c.v_plausible_max_v, 0},
    {"t_plausible_min_c", &c.t_plausible_min_c, 0}, {"t_plausible_max_c", &c.t_plausible_max_c, 0},
    {"bal_delta_v", &c.bal_delta_v, 0}, {"bal_min_v", &c.bal_min_v, 0},
    {"bal_max_abs_current_a", &c.bal_max_abs_current_a, 0}, {"bal_filter_tau_s", &c.bal_filter_tau_s, 0},
  };
  const int nf = sizeof(fields) / sizeof(fields[0]);
  for (int a = 1; a < argc; a++) {
    char* eq = strchr(argv[a], '=');
    if (!eq) { fprintf(stderr, "bad arg %s\n", argv[a]); return 2; }
    *eq = '\0';
    int k = 0;
    for (; k < nf; k++) {
      if (strcmp(fields[k].name, argv[a]) == 0) {
        if (fields[k].f) *fields[k].f = (float)atof(eq + 1);
        else *fields[k].b = atoi(eq + 1) != 0;
        break;
      }
    }
    if (k == nf) { fprintf(stderr, "unknown key %s\n", argv[a]); return 2; }
  }

  BmsState s;
  bms_init(&s);
  printf("READY\n");
  fflush(stdout);
  char line[BMS_LINE_MAX + 8];
  while (fgets(line, sizeof(line), stdin)) {
    BmsFrame f;
    if (bms_parse_frame(line, &f)) {
      BmsOutput o = bms_step(&s, &c, &f);
      char out[32];
      bms_format_status(&o, out, sizeof(out));
      fputs(out, stdout);
    } else {
      fputs("E,parse\n", stdout);
    }
    fflush(stdout);
  }
  return 0;
}
