#ifndef PINMAP_ARDUINO_RP2040_U1_H
#define PINMAP_ARDUINO_RP2040_U1_H

/*
 * Auto-generated Arduino pinmap for RP2040
 * Generated: 1970-01-01 00:00:00 UTC
 * Generator: PinmapGen 0.6.0
 * Generation: 2e6031e11fbcfcf2
 * Source: netlist.csv (sha256 28179251cd2e813f)
 * Profile: rp2040 (builtin, sha256 8c4d27db6db43a79)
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
#define BUTTON_IN 14  // Push Button Input

// I2C Pins
#define I2C_SCL 5  // I2C Serial Clock (I2C)
#define I2C_SDA 4  // I2C Serial Data (I2C)

// Analog Pins
#define LIGHT_ANALOG 26  // Analog to Digital Converter

// Other Pins
#define SENSOR_DATA 2  // General Purpose I/O

// Indicators Pins
#define STATUS_LED 15  // Light Emitting Diode

// ========================================
// Helper Macros
// ========================================

// Digital I/O helpers
#define PIN_INPUT(pin)          pinMode(pin, INPUT)
#define PIN_INPUT_PULLUP(pin)   pinMode(pin, INPUT_PULLUP)
#define PIN_OUTPUT(pin)         pinMode(pin, OUTPUT)
#define READ_PIN(pin)           digitalRead(pin)
#define WRITE_PIN(pin, val)     digitalWrite(pin, val)

// ADC helpers
#define ADC_READ(pin)           analogRead(pin)
#define ADC_READ_VOLTAGE(pin)   (analogRead(pin) * 3.3f / 1023.0f)  // 3.3 V reference, 10-bit analogRead (core default)

// I2C setup helpers
#include <Wire.h>
#define SETUP_I2C(freq) \
    do { \
        Wire.setSDA(I2C_SDA); \
        Wire.setSCL(I2C_SCL); \
        Wire.begin(); \
        Wire.setClock(freq); \
    } while (0)

#endif // PINMAP_ARDUINO_RP2040_U1_H
