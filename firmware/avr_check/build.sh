#!/bin/sh
# Compile the BMS core for an ATmega328P (Arduino Uno) and print flash/RAM use.
# Needs avr-gcc (Ubuntu: sudo apt-get install gcc-avr avr-libc). Size check only: the Arduino
# core (Serial, setup/loop) is not linked here; arduino_bms.ino adds it in the Arduino IDE.
set -e
cd "$(dirname "$0")"
F=../arduino_bms
avr-g++ -mmcu=atmega328p -Os -std=gnu++11 -Wall -Wextra -Werror -ffunction-sections -fdata-sections \
  -Wl,--gc-sections -I$F avr_check.cpp $F/bms_core.cpp -o avr_check.elf
avr-size --mcu=atmega328p -C avr_check.elf 2>/dev/null || avr-size avr_check.elf
