// Size check only: links the BMS core for an ATmega328P (Arduino Uno) without the Arduino core.
#include "bms_core.h"
static BmsConfig cfg; static BmsState st; static char out[32];
static const char frame[] = "M,100,5000,3100,3100,3100,3100,3100,3100,3100,3100,3100,3100,3100,3100,3100,3100,3100,3100,250,250,250,250,250,250,250,250,250,250,250,250,250,250,250,250,0";
volatile uint8_t sink;
int main() {
  bms_default_config(&cfg); bms_init(&st);
  BmsFrame f;
  if (bms_parse_frame(frame, &f)) { BmsOutput o = bms_step(&st, &cfg, &f); sink = (uint8_t)bms_format_status(&o, out, sizeof out); }
  for (;;) {}
}
