"""
Arduino C++ Header Emitter for PinmapGen.

Generates pinmap_arduino.h files for Arduino/PlatformIO projects with role-aware helpers.
"""

import re
from pathlib import Path
from typing import Any

from . import get_build_timestamp
from .connections import natural_key
from .diagnostics import DiagnosticCollector
from .naming import (
    build_name_map,
    comment_text,
    identifier_names,
    indexed_names,
    split_multi_pin,
)
from .naming import sanitize_net_name as _sanitize_net_name
from .provenance import INVALID_NOTICE, banner_lines, is_invalid
from .roles import PinRole, analyze_roles, pairs_from_canonical


def emit_arduino_header(
    canonical_dict: dict[str, Any], output_path: Path | str
) -> None:
    """
    Generate Arduino C++ header file from canonical dictionary with role-aware helpers.

    Args:
        canonical_dict: Canonical pinmap dictionary with pins and differential pairs
        output_path: Path to output header file
    """
    # Ensure we have a Path object
    if isinstance(output_path, str):
        output_path = Path(output_path)

    # Create output directory if it doesn't exist
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Generate header code with role analysis
    code = generate_arduino_with_roles(canonical_dict)

    # Write to file
    with output_path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(code)


# Legacy sentinel returned by _arduino_pin_literal() for a pin that has no
# Arduino pin number. It is never written into a header any more: such a
# pin is reported as an E401 diagnostic before generation, and a header
# rendered anyway carries an #error line instead of a usable-looking value.
_NO_ARDUINO_PIN = "255"

# Arduino Uno mapping: variants/standard/pins_arduino.h of the Arduino AVR
# core (checked against 1.8.8 in the 0.6.0 corrective pass).
_UNO_PIN_MAP = {
    "PD0": "0", "PD1": "1", "PD2": "2", "PD3": "3",
    "PD4": "4", "PD5": "5", "PD6": "6", "PD7": "7",
    "PB0": "8", "PB1": "9", "PB2": "10", "PB3": "11",
    "PB4": "12", "PB5": "13",
    "PC0": "A0", "PC1": "A1", "PC2": "A2",
    "PC3": "A3", "PC4": "A4", "PC5": "A5",
}

# Arduino Mega 2560 mapping: variants/mega/pins_arduino.h of the Arduino
# AVR core (checked against 1.8.8), digital 0-53 then A0-A15.
_MEGA_DIGITAL = [
    "PE0", "PE1", "PE4", "PE5", "PG5", "PE3", "PH3", "PH4", "PH5", "PH6",
    "PB4", "PB5", "PB6", "PB7", "PJ1", "PJ0", "PH1", "PH0", "PD3", "PD2",
    "PD1", "PD0", "PA0", "PA1", "PA2", "PA3", "PA4", "PA5", "PA6", "PA7",
    "PC7", "PC6", "PC5", "PC4", "PC3", "PC2", "PC1", "PC0", "PD7", "PG2",
    "PG1", "PG0", "PL7", "PL6", "PL5", "PL4", "PL3", "PL2", "PL1", "PL0",
    "PB3", "PB2", "PB1", "PB0",
]
_MEGA_ANALOG = [
    "PF0", "PF1", "PF2", "PF3", "PF4", "PF5", "PF6", "PF7",
    "PK0", "PK1", "PK2", "PK3", "PK4", "PK5", "PK6", "PK7",
]
_MEGA_PIN_MAP = {p: str(i) for i, p in enumerate(_MEGA_DIGITAL)}
_MEGA_PIN_MAP.update({p: f"A{i}" for i, p in enumerate(_MEGA_ANALOG)})

# Arduino Zero mapping: variants/arduino_zero/variant.cpp of ArduinoCore-samd
# (checked against 1.8.14), D0-D13, A0-A5 and the Zero's SDA/SCL pins 20/21.
_ZERO_PIN_MAP = {
    "PA11": "0", "PA10": "1", "PA14": "2", "PA09": "3", "PA08": "4",
    "PA15": "5", "PA20": "6", "PA21": "7", "PA06": "8", "PA07": "9",
    "PA18": "10", "PA16": "11", "PA19": "12", "PA17": "13",
    "PA02": "A0", "PB08": "A1", "PB09": "A2",
    "PA04": "A3", "PA05": "A4", "PB02": "A5",
    "PA22": "20", "PA23": "21",
}

# Board pin maps keyed by MCU profile name. atsamd51 is absent on purpose:
# SAMD51 boards (Metro M4, Feather M4, …) each use a different mapping, so
# its pins fall back to _NO_ARDUINO_PIN rather than guessing a board.
_BOARD_PIN_MAPS = {
    "atmega328p": _UNO_PIN_MAP,
    "atmega2560": _MEGA_PIN_MAP,
    "atsamd21": _ZERO_PIN_MAP,
}

# The board whose numbering each table above is. It is stated in the
# generated header, because the numbers are wrong for a board (or a core)
# that numbers the same MCU's pins differently.
_REFERENCE_BOARD = {
    "atmega328p": "Arduino Uno",
    "atmega2560": "Arduino Mega 2560",
    "atsamd21": "Arduino Zero",
}

# Families for which no Arduino pin number is written at all, with the
# reason shown to the user (diagnostic E402). An nRF52840 pin has no
# Arduino number of its own: each board's variant table assigns one, the
# tables differ between boards, and PinmapGen has no verified table for
# any of them. Until 0.6.0 the Nordic number (port * 32 + pin) was
# written instead, which addresses a different pin on, for example, the
# Adafruit Feather nRF52840.
_NO_ARDUINO_NUMBERING = {
    "nrf": (
        "Arduino pin numbers on nRF52840 boards are assigned by each "
        "board's variant table, the tables differ from board to board "
        "(the Adafruit nRF52 core does not number Feather nRF52840 pins "
        "by their Nordic P0.xx/P1.xx numbers), and PinmapGen has no "
        "verified table for any nRF52840 board"
    ),
}


def _mcu_family(mcu: str) -> str:
    """Classify an MCU profile name into an Arduino-core family."""
    m = mcu.lower()
    if m.startswith("rp2"):
        return "rp2"
    if m.startswith("esp32"):
        return "esp"
    if m.startswith("stm32"):
        return "stm32"
    if m.startswith("atmega"):
        return "avr"
    if m.startswith("atsamd"):
        return "sam"
    if m.startswith("nrf"):
        return "nrf"
    return "unknown"


def arduino_pin_value(pin_name: str, mcu: str = "") -> str | None:
    """Arduino pin value for an MCU pin, or ``None`` if there is none.

    ``None`` means the mapping cannot be represented: the reference board
    table has no entry for the pin, or the pin name follows no convention
    this emitter knows. Nothing is guessed from the digits in a name.
    """
    token = pin_name.strip().upper()
    if not token:
        return None
    family = _mcu_family(mcu)
    if family in _NO_ARDUINO_NUMBERING:
        return None
    if family in ("avr", "sam"):
        return _BOARD_PIN_MAPS.get(mcu.lower(), {}).get(token)
    rp_match = re.fullmatch(r"GP(\d+)", token)
    if rp_match:
        return rp_match.group(1)
    gpio_match = re.fullmatch(r"GPIO(\d+)", token)
    if gpio_match:
        return gpio_match.group(1)
    if re.fullmatch(r"P([A-Z])(\d+)", token):
        return token  # STM32duino defines PA10 etc. as pin numbers
    return None


def preflight_arduino(
    canonical_dict: dict[str, Any], collector: DiagnosticCollector,
) -> None:
    """Report mappings the Arduino header cannot represent (before writing)."""
    mcu = canonical_dict.get("mcu", "")
    reason = _NO_ARDUINO_NUMBERING.get(_mcu_family(mcu))
    if reason is not None:
        # One diagnostic for the format, not one per pin: no pin of this
        # MCU can be given a number, whatever the netlist contains.
        collector.add(
            "E402",
            f"The Arduino header (pinmap_arduino.h) cannot be generated "
            f"for {mcu.upper()}: {reason}. No Arduino pin constants were "
            "written.",
            stage="preflight", output_format="arduino",
            hint="Rerun with --no-arduino to generate the other formats; "
                 "in Arduino code use the pin names your board's variant "
                 "defines.",
        )
        return
    for net, pin_list in canonical_dict.get("pins", {}).items():
        for pin in pin_list:
            if arduino_pin_value(pin, mcu) is None:
                collector.add(
                    "E401",
                    f"Net '{net}' is on {pin}, which has no Arduino pin "
                    f"number for {mcu.upper() or 'this MCU'}"
                    + (
                        " (the profile has no board pin table)"
                        if _mcu_family(mcu) in ("avr", "sam")
                        and mcu.lower() not in _BOARD_PIN_MAPS
                        else ""
                    )
                    + ". The Arduino header cannot represent it.",
                    stage="preflight", net=net, pin=pin,
                    output_format="arduino",
                    hint="Move the signal to a pin the board exposes, or "
                         "skip the Arduino header with --no-arduino.",
                )


def _arduino_pin_literal(pin_name: str, mcu: str = "") -> str:
    """Return the Arduino-compatible pin literal for a given MCU pin name.

    RP2040:   ``GP4``    → ``4``
    ESP32:    ``GPIO21`` → ``21``
    STM32:    ``PA10``   → ``PA10``  (STM32duino defines these as pin numbers)
    nRF52840: no value (board variant tables differ; see E402)
    AVR/SAMD: board map  → ``13`` / ``A4`` (Uno, Mega, Zero mappings)

    Args:
        pin_name: Normalized MCU pin name.
        mcu: MCU profile name, used to select board pin maps.

    Returns:
        Pin literal suitable for an Arduino ``#define`` value.
    """
    value = arduino_pin_value(pin_name, mcu)
    return value if value is not None else _NO_ARDUINO_PIN


def _reference_board_lines(mcu: str) -> list[str]:
    """Header comment naming the board the pin numbers belong to."""
    board = _REFERENCE_BOARD.get(mcu.lower())
    if board is None:
        return []
    return [
        " *",
        f" * Pin numbers are those of the {board}. A board or core that",
        " * numbers this MCU's pins differently needs its own numbers.",
    ]


def generate_arduino_with_roles(canonical_dict: dict[str, Any]) -> str:
    """
    Generate enhanced Arduino header with role-aware structures and helpers.

    Args:
        canonical_dict: Canonical pinmap dictionary

    Returns:
        Enhanced C++ header code string
    """
    lines = []

    # Header guard and includes. The guard embeds the MCU and reference
    # designator so two generated pinmaps in one project (two MCUs on a
    # board, or two boards) don't silently no-op each other's include.
    mcu = canonical_dict.get("mcu", "unknown").upper()
    mcu_ref = str(canonical_dict.get("mcu_ref", "") or "").upper()
    guard_tag = re.sub(r"[^A-Z0-9]+", "_", f"{mcu}_{mcu_ref}".strip("_"))
    guard_name = f"PINMAP_ARDUINO_{guard_tag}_H".replace("__", "_")
    timestamp = get_build_timestamp()

    lines.extend(
        [
            f"#ifndef {guard_name}",
            f"#define {guard_name}",
            "",
            "/*",
            f" * Auto-generated Arduino pinmap for {mcu}",
            f" * Generated: {timestamp}",
            *(f" * {line}" for line in banner_lines(canonical_dict)),
            " *",
            " * This file contains pin definitions, helper structures, and macros",
            " * for easy hardware access in Arduino/PlatformIO projects.",
            *_reference_board_lines(canonical_dict.get("mcu", "")),
            " */",
            "",
        ]
    )
    if is_invalid(canonical_dict):
        lines.extend([f'#error "PinmapGen: {INVALID_NOTICE}"', ""])
    lines.extend(["#include <Arduino.h>", ""])

    # Nets wired to several MCU pins get one indexed constant per pin (see
    # naming.split_multi_pin); everything below works on single-pin nets.
    all_pins_map = canonical_dict.get("pins", {})
    single_pins, multi_pin_nets = split_multi_pin(all_pins_map)
    name_lookup_all = build_name_map(identifier_names(all_pins_map))[0]
    if multi_pin_nets:
        canonical_dict = {**canonical_dict, "pins": single_pins}

    # Analyze roles if pins are available
    if "pins" in canonical_dict:
        # Convert canonical pins format to role analyzer format
        pins_for_analysis = {}
        for net_name, pin_list in canonical_dict["pins"].items():
            pins_for_analysis[net_name] = {
                "pin": pin_list[0] if pin_list else "UNKNOWN",
                "component": canonical_dict.get("mcu", "UNKNOWN"),
                "ref_des": canonical_dict.get("mcu_ref", "UNKNOWN"),
            }

        pin_infos, bus_groups = analyze_roles(pins_for_analysis)
        # Differential pairs come from the canonical detector, so every
        # output file agrees on the same pairs.
        diff_pairs = pairs_from_canonical(canonical_dict, pin_infos)

        # Generate pin constants grouped by role
        lines.extend(
            [
                "// ========================================",
                "// Pin Definitions",
                "// ========================================",
                "",
            ]
        )

        # One shared, order-independent name map (reserved-aware) so every
        # output format emits the same constant for the same net, and a
        # net named MOSI/SCK/A0/... can never #define over the Arduino
        # core's own symbols inside <SPI.h>/<Wire.h>.
        name_lookup: dict[str, str] = name_lookup_all

        # Group constants by bus/function
        mcu_name = canonical_dict.get("mcu", "")
        for group_name, pins in bus_groups.items():
            if pins:
                lines.append(f"// {group_name} Pins")
                for pin_info in pins:
                    pin_val = arduino_pin_value(pin_info.pin_name, mcu_name)
                    const_name = name_lookup[pin_info.net_name]
                    if pin_val is None:
                        # Never a usable-looking value for a pin that has
                        # no Arduino number: stop the build instead.
                        lines.append(
                            f'#error "PinmapGen: {const_name} '
                            f"({pin_info.pin_name}) has no Arduino pin "
                            'number for this MCU"'
                        )
                        continue
                    comment = f"  // {pin_info.description}"
                    lines.append(f"#define {const_name} {pin_val}{comment}")
                lines.append("")

        if multi_pin_nets:
            lines.extend(
                [
                    "// Multi-pin nets: one indexed constant per pin, no"
                    " single constant for the net",
                ]
            )
            for net in sorted(multi_pin_nets, key=natural_key):
                pin_list = multi_pin_nets[net]
                for pseudo, pin in zip(
                    indexed_names(net, len(pin_list)), pin_list, strict=True
                ):
                    const_name = name_lookup[pseudo]
                    pin_val = arduino_pin_value(pin, mcu_name)
                    if pin_val is None:
                        lines.append(
                            f'#error "PinmapGen: {const_name} ({pin}) has '
                            'no Arduino pin number for this MCU"'
                        )
                        continue
                    lines.append(
                        f"#define {const_name} {pin_val}"
                        f"  // net {comment_text(net)} on {pin}"
                        f" ({len(pin_list)} pins share this net)"
                    )
            lines.append("")

        # Generate differential pair structures
        if diff_pairs:
            lines.extend(
                [
                    "// ========================================",
                    "// Differential Pair Structures",
                    "// ========================================",
                    "",
                ]
            )

            for pair in diff_pairs:
                if pair[0].role == PinRole.USB_DP:
                    pos_const = name_lookup.get(
                        pair[0].net_name, _sanitize_net_name(pair[0].net_name)
                    )
                    neg_const = name_lookup.get(
                        pair[1].net_name, _sanitize_net_name(pair[1].net_name)
                    )

                    lines.extend(
                        [
                            "struct USBPins {",
                            f"    static constexpr auto DP = {pos_const};  // {pair[0].description}",
                            f"    static constexpr auto DN = {neg_const};  // {pair[1].description}",
                            "};",
                            "",
                        ]
                    )

                elif pair[0].role == PinRole.CAN_H:
                    pos_const = name_lookup.get(
                        pair[0].net_name, _sanitize_net_name(pair[0].net_name)
                    )
                    neg_const = name_lookup.get(
                        pair[1].net_name, _sanitize_net_name(pair[1].net_name)
                    )

                    lines.extend(
                        [
                            "struct CANPins {",
                            f"    static constexpr auto H = {pos_const};  // {pair[0].description}",
                            f"    static constexpr auto L = {neg_const};  // {pair[1].description}",
                            "};",
                            "",
                        ]
                    )

        # Generate helper macros
        lines.extend(
            [
                "// ========================================",
                "// Helper Macros",
                "// ========================================",
                "",
            ]
        )

        # Digital I/O macros
        lines.extend(
            [
                "// Digital I/O helpers",
                "#define PIN_INPUT(pin)          pinMode(pin, INPUT)",
                "#define PIN_INPUT_PULLUP(pin)   pinMode(pin, INPUT_PULLUP)",
                "#define PIN_OUTPUT(pin)         pinMode(pin, OUTPUT)",
                "#define READ_PIN(pin)           digitalRead(pin)",
                "#define WRITE_PIN(pin, val)     digitalWrite(pin, val)",
                "",
            ]
        )

        # PWM helper
        family = _mcu_family(mcu_name)
        pwm_pins = [p for p in pin_infos if p.role == PinRole.PWM]
        if pwm_pins:
            pwm_lines = [
                "// PWM helpers",
                "#define PWM_WRITE(pin, val)     analogWrite(pin, val)",
            ]
            if family == "rp2":
                pwm_lines.append(
                    "#define PWM_FREQ(pin, freq)     analogWriteFreq(freq)"
                )
            pwm_lines.append("")
            lines.extend(pwm_lines)

        # ADC helper — voltage math depends on the core's default reference
        # and analogRead resolution.
        adc_pins = [p for p in pin_infos if p.role == PinRole.ADC]
        if adc_pins:
            if family == "avr":
                adc_expr = "(analogRead(pin) * 5.0f / 1023.0f)"
                adc_note = "// 5 V reference, 10-bit analogRead"
            elif family == "esp":
                adc_expr = "(analogRead(pin) * 3.3f / 4095.0f)"
                adc_note = "// 3.3 V reference, 12-bit analogRead (ESP32 default)"
            else:
                # RP2040, STM32, SAMD, nRF cores default analogRead to 10-bit.
                adc_expr = "(analogRead(pin) * 3.3f / 1023.0f)"
                adc_note = "// 3.3 V reference, 10-bit analogRead (core default)"
            lines.extend(
                [
                    "// ADC helpers",
                    "#define ADC_READ(pin)           analogRead(pin)",
                    f"#define ADC_READ_VOLTAGE(pin)   {adc_expr}  {adc_note}",
                    "",
                ]
            )

        # Bus setup helpers
        i2c_groups = {k: v for k, v in bus_groups.items() if k.startswith("I2C")}
        if i2c_groups:
            lines.extend(
                [
                    "// I2C setup helpers",
                    "#include <Wire.h>",
                ]
            )

            for i2c_name, pins in i2c_groups.items():
                sda_pin = next((p for p in pins if p.role == PinRole.I2C_SDA), None)
                scl_pin = next((p for p in pins if p.role == PinRole.I2C_SCL), None)

                if sda_pin and scl_pin:
                    func_name = f"SETUP_{i2c_name}"
                    sda_const = name_lookup.get(
                        sda_pin.net_name, _sanitize_net_name(sda_pin.net_name)
                    )
                    scl_const = name_lookup.get(
                        scl_pin.net_name, _sanitize_net_name(scl_pin.net_name)
                    )

                    if family in ("rp2", "stm32"):
                        # Philhower RP2040 and STM32duino support pin remap
                        # via Wire.setSDA/setSCL.
                        body = [
                            f"        Wire.setSDA({sda_const}); \\",
                            f"        Wire.setSCL({scl_const}); \\",
                            "        Wire.begin(); \\",
                            "        Wire.setClock(freq); \\",
                        ]
                    elif family == "esp":
                        body = [
                            f"        Wire.begin({sda_const}, {scl_const}, freq); \\",
                        ]
                    else:
                        # AVR / SAMD / nRF cores use fixed board I2C pins.
                        body = [
                            "        /* I2C pins are fixed by the board"
                            " variant on this core */ \\",
                            "        Wire.begin(); \\",
                            "        Wire.setClock(freq); \\",
                        ]

                    lines.extend(
                        [
                            f"#define {func_name}(freq) \\",
                            "    do { \\",
                            *body,
                            "    } while (0)",
                            "",
                        ]
                    )

        # SPI setup helpers
        spi_groups = {k: v for k, v in bus_groups.items() if k.startswith("SPI")}
        if spi_groups:
            lines.extend(
                [
                    "// SPI setup helpers",
                    "#include <SPI.h>",
                ]
            )

            for spi_name, pins in spi_groups.items():
                mosi_pin = next((p for p in pins if p.role == PinRole.SPI_MOSI), None)
                miso_pin = next((p for p in pins if p.role == PinRole.SPI_MISO), None)
                sck_pin = next((p for p in pins if p.role == PinRole.SPI_SCK), None)

                if mosi_pin and miso_pin and sck_pin:
                    func_name = f"SETUP_{spi_name}"
                    mosi_const = name_lookup.get(
                        mosi_pin.net_name, _sanitize_net_name(mosi_pin.net_name)
                    )
                    miso_const = name_lookup.get(
                        miso_pin.net_name, _sanitize_net_name(miso_pin.net_name)
                    )
                    sck_const = name_lookup.get(
                        sck_pin.net_name, _sanitize_net_name(sck_pin.net_name)
                    )

                    if family == "rp2":
                        body = [
                            f"        SPI.setMOSI({mosi_const}); \\",
                            f"        SPI.setMISO({miso_const}); \\",
                            f"        SPI.setSCK({sck_const}); \\",
                            "        SPI.begin(); \\",
                        ]
                    elif family == "stm32":
                        # STM32duino names the clock setter setSCLK.
                        body = [
                            f"        SPI.setMOSI({mosi_const}); \\",
                            f"        SPI.setMISO({miso_const}); \\",
                            f"        SPI.setSCLK({sck_const}); \\",
                            "        SPI.begin(); \\",
                        ]
                    elif family == "esp":
                        body = [
                            f"        SPI.begin({sck_const}, {miso_const}, {mosi_const}); \\",
                        ]
                    else:
                        # AVR / SAMD / nRF cores use fixed board SPI pins.
                        body = [
                            "        /* SPI pins are fixed by the board"
                            " variant on this core */ \\",
                            "        SPI.begin(); \\",
                        ]

                    lines.extend(
                        [
                            f"#define {func_name}() \\",
                            "    do { \\",
                            *body,
                            "    } while (0)",
                            "",
                        ]
                    )

    else:
        # Fallback if no pin data
        lines.extend(
            [
                "// No pin data available",
                "// Please check your netlist input",
                "",
            ]
        )

    # Close header guard
    lines.extend(
        [
            f"#endif // {guard_name}",
            "",
        ]
    )

    return "\n".join(lines)
