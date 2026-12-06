#ifndef PINMAP_ARDUINO_RP2040_U1_H
#define PINMAP_ARDUINO_RP2040_U1_H

/*
 * Auto-generated Arduino pinmap for RP2040
 * Generated: 1970-01-01 00:00:00 UTC
 * Generator: PinmapGen 0.6.0
 * Generation: e6f911cc21e8d505
 * Source: netlist.csv (sha256 0f58203ef59fe356)
 * Profile: rp2040 (builtin, sha256 5c220de270a135a0)
 * MCU reference: U1
 *
 * This file contains pin definitions, helper structures, and macros
 * for easy hardware access in Arduino/PlatformIO projects.
 */

#include <Arduino.h>

// ========================================
// Pin Definitions
// ========================================

// Inputs Pins
#define BUTTON_1 5  // Push Button Input
#define BUTTON_2 6  // Push Button Input

// Indicators Pins
#define LED_BLUE 4  // Light Emitting Diode
#define LED_GREEN 3  // Light Emitting Diode
#define LED_RED 2  // Light Emitting Diode

// ========================================
// Helper Macros
// ========================================

// Digital I/O helpers
#define PIN_INPUT(pin)          pinMode(pin, INPUT)
#define PIN_INPUT_PULLUP(pin)   pinMode(pin, INPUT_PULLUP)
#define PIN_OUTPUT(pin)         pinMode(pin, OUTPUT)
#define READ_PIN(pin)           digitalRead(pin)
#define WRITE_PIN(pin, val)     digitalWrite(pin, val)

#endif // PINMAP_ARDUINO_RP2040_U1_H
