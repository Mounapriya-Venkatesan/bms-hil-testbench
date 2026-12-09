// arduino_bms.ino - BMS firmware for an Arduino, driven by the bmstest harness over USB serial.
// Each line from the PC is one measurement frame; the board answers with its contactor,
// fault, and balancing decisions. The protection logic lives in bms_core.cpp.
//
// Status: compiled and run on a desktop host in software-in-the-loop (firmware/host).
// Not yet flashed to or run on a physical board.
//
// Run on hardware:   python -m bmstest sil --port /dev/ttyACM0 --bms-config configs/bms_v2.json --out reports/hil
// (Windows: --port COM3). The board resets when the port opens; the harness waits for "READY".

#include "bms_core.h"

static BmsConfig cfg;
static BmsState state;
static char line[BMS_LINE_MAX];
static size_t pos = 0;

void setup() {
  Serial.begin(115200);
  bms_default_config(&cfg);
  bms_init(&state);
  Serial.println("READY");
}

void loop() {
  while (Serial.available() > 0) {
    char ch = (char)Serial.read();
    if (ch == '\n') {
      line[pos] = '\0';
      pos = 0;
      BmsFrame f;
      if (bms_parse_frame(line, &f)) {
        BmsOutput o = bms_step(&state, &cfg, &f);
        char out[32];
        bms_format_status(&o, out, sizeof(out));
        Serial.print(out);
      } else {
        Serial.println("E,parse");
      }
    } else if (pos < BMS_LINE_MAX - 1) {
      line[pos++] = ch;
    } else {
      pos = 0;  // overlong line: drop it
    }
  }
}
