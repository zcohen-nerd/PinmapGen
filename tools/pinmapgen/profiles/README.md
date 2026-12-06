# PinmapGen MCU Profiles

This directory contains **TOML-based MCU profile definitions** that PinmapGen
uses to normalise, validate, and emit pin mappings for different
microcontrollers.

## Quick start — using built-in profiles

PinmapGen ships with profiles for these MCUs:

| Profile name  | MCU                | Family |
|---------------|--------------------|--------|
| `rp2040`      | Raspberry Pi RP2040 | rp2    |
| `rp2350`      | Raspberry Pi RP2350 | rp2    |
| `esp32`       | Espressif ESP32     | esp    |
| `esp32s3`     | Espressif ESP32-S3  | esp    |
| `esp32c3`     | Espressif ESP32-C3  | esp    |
| `stm32g0`     | ST STM32G071       | stm32  |
| `stm32f411`   | ST STM32F411       | stm32  |
| `stm32h743`   | ST STM32H743       | stm32  |
| `nrf52840`    | Nordic nRF52840    | nrf    |
| `atmega328p`  | Microchip ATmega328P | avr  |
| `atmega2560`  | Microchip ATmega2560 | avr  |
| `atsamd21`    | Microchip ATSAMD21 | sam    |
| `atsamd51`    | Microchip ATSAMD51 | sam    |

List them at any time:

```bash
python -m tools.pinmapgen.cli --list-mcus
```

---

## Creating your own profile

Drop a `.toml` file into a directory and point PinmapGen at it:

```bash
python -m tools.pinmapgen.cli \
  --csv netlist.csv --mcu my_mcu --mcu-ref U1 \
  --profile-dir ./my_profiles
```

### Minimal profile

```toml
[profile]
schema_version = 1
name = "my_mcu"
display_name = "My Custom MCU"
description = "A custom MCU for my project"

[normalization]
canonical_prefix = "P"
allow_numeric = true

[[normalization.patterns]]
regex  = "GPIO(\\d+)"
output = "P{0}"

[[pins.groups]]
range        = { prefix = "P", start = 0, end = 15 }
capabilities = ["gpio"]
```

That's it — 14 lines. PinmapGen will normalise `GPIO5` → `P5`, validate
pin assignments, and emit all output formats. A bare `5` is accepted as
`P5` only when the user also passes `--allow-numeric-pins` (see below).

### Full profile schema

```toml
# ── Profile metadata ──────────────────────────────────────────────────────
[profile]
schema_version = 1               # REQUIRED — must be 1
name         = "my_mcu"          # CLI identifier (lowercase, no spaces)
display_name = "My MCU"          # Human-readable name
description  = "Short blurb"    # Optional description
family       = "custom"          # Optional family tag

# ── Pin name normalisation ────────────────────────────────────────────────
[normalization]
canonical_prefix = "P"           # Prefix for canonical pin names
allow_numeric    = true          # Bare numbers CAN be read as pins ("0" → "P0").
                                 # Only used when the user passes
                                 # --allow-numeric-pins; otherwise a bare
                                 # number is error E202 (it may be a pad number).

# Regex patterns (tried in order, first match wins).
# Capture groups → {0}, {1}, … in output template.
# {n:0W} zero-pads group n to width W — use when canonical names are
# zero-padded (e.g. output "P{0}_{1:02}" turns P0.5 into P0_05).
[[normalization.patterns]]
regex  = "GPIO(\\d+)"
output = "P{0}"

# Direct name aliases (keys are matched case-insensitively). Only for a
# name that is a function of exactly one pin of the chip on every board and
# package (a debug or reset function, a fixed analog channel). Never for a
# board label - see "rejected" below.
[normalization.aliases]
SWDIO = "P13"

# Names that must NOT be guessed: the value is the explanation shown to the
# user (error E205). Use it for a name that means different pins on
# different packages or boards - D13, A0, LED, BUILTIN and other
# development-board labels belong here, with the pin the label has on a
# named reference board, so the user knows what to write instead.
[normalization.rejected]
ADC0 = "ADC channel names differ between packages; name the GPIO instead"
LED  = "LED is a board label, not a pin name; on the Example board it is P13"

# ── Pin definitions ───────────────────────────────────────────────────────

# Groups: many pins with the same capabilities.
# Use 'range' for sequential pins or 'names' for an explicit list.
[[pins.groups]]
range        = { prefix = "P", start = 0, end = 7 }
capabilities = ["gpio", "pwm"]

[[pins.groups]]
names        = ["P8", "P9", "P10"]
capabilities = ["gpio", "adc"]

# Individual pins: add/override capabilities, set special-function info.
[[pins.individual]]
name                   = "P0"
add_capabilities       = ["uart_rx"]     # added on top of group caps
special_function       = "Reset Pin"     # verbose (docs, markdown)
special_function_short = "RESET"         # concise (code comments)
warnings               = ["P0 is used for reset by default"]

# To REPLACE (not extend) capabilities, use 'capabilities' instead:
# [[pins.individual]]
# name         = "P15"
# capabilities = ["gpio"]

# ── Peripherals ───────────────────────────────────────────────────────────
[[peripherals]]
name     = "UART"
instance = 0
pins     = { tx = "P1", rx = "P0" }

[[peripherals]]
name     = "SPI"
instance = 0
pins     = { mosi = "configurable", miso = "configurable", sck = "configurable" }

# ── Non-GPIO pins of the schematic symbol (0.6.0+) ────────────────────────
# Pins that exist on the MCU's symbol but are not firmware-controlled GPIOs.
# A netlist row for one of them is accounted for (kind "non_gpio" in
# pinmap.json) instead of failing as an unknown pin. List only dedicated
# pins here - a multifunction pin that can be a GPIO belongs in [pins].
# category: supply, ground, exposed_pad, oscillator, reference, reset, debug,
#           usb, flash, rf, no_connect, board_power, other
[[non_gpio]]
category = "supply"
names    = ["VDD", "VDDA"]
patterns = ["VDD_?\\d+"]          # optional regexes (full match)

# A pin that is normally something else but that the chip can also drive as
# a GPIO (flash pins, USB pins) may be listed only with a gpio_capable
# note. Every use of such a pin is then reported (I204) with this text, so
# a design that does use it as a GPIO is not left out without a word.
[[non_gpio]]
category     = "flash"
names        = ["QSPI_SS"]
gpio_capable = "QSPI_SS normally selects the flash; the chip can also use it as a GPIO."
```

Rules for `[[non_gpio]]` (they are what keeps a connection from vanishing):

- List a name only if the manufacturer's pin table shows it is never a
  GPIO, and say in a comment which document and table that is.
- A pin that is a GPIO with an extra function (a reset or crystal function
  on a port pin) is **not** a non-GPIO pin. Leave it out; its port name
  resolves, and a symbol name such as `PC6/RESET` resolves to the port pin.
- Pins that exist only on a board or module (`VBUS`, `VSYS`, `3V3_EN`) go
  in category `board_power`, never in `supply`.
- Do not add a name because a net of that name is usually a rail. Pins are
  classified by pin name only, never by net name.

### What happens to a pin name

For every connection of the MCU, PinmapGen looks the name up in this order
and never guesses beyond it:

1. a name listed in `[normalization.rejected]` → error `E205`
2. a canonical pin name, an alias, or a `[[normalization.patterns]]` match
   → that GPIO
3. a `[[non_gpio]]` name or pattern → accounted for, not in the pin map
4. a bare number → error `E202`, or the GPIO with that number when the
   user passed `--allow-numeric-pins` and the profile allows it
5. a compound symbol name such as `GPIO5/SDA` or `PA5_ADC` whose parts name
   exactly one pin → that GPIO, with notice `N202`; more than one → `E204`
6. anything else → error `E201`

Canonical pin names must start with a letter and contain only letters,
digits and underscores, because they are written into generated code.

### Capability values

Use any of these lowercase strings in the `capabilities` /
`add_capabilities` arrays:

| Value       | Meaning            |
|-------------|--------------------|
| `gpio`      | General-purpose I/O |
| `adc`       | Analog-to-digital   |
| `dac`       | Digital-to-analog   |
| `pwm`       | PWM output          |
| `i2c_sda`   | I²C data            |
| `i2c_scl`   | I²C clock           |
| `spi_mosi`  | SPI MOSI            |
| `spi_miso`  | SPI MISO            |
| `spi_sck`   | SPI clock           |
| `spi_cs`    | SPI chip-select     |
| `uart_tx`   | UART transmit       |
| `uart_rx`   | UART receive        |
| `can_tx`    | CAN transmit        |
| `can_rx`    | CAN receive         |
| `usb_dp`    | USB D+              |
| `usb_dm`    | USB D−              |
| `i2s_data`  | I²S data            |
| `i2s_bclk`  | I²S bit clock       |
| `i2s_lrclk` | I²S L/R clock       |

### Pin naming conventions

| MCU family | Canonical format | Example  |
|------------|------------------|----------|
| RP2040/2350 | `GP<n>`         | `GP0`    |
| ESP32      | `GPIO<n>`        | `GPIO21` |
| STM32      | `P<port><n>`     | `PA13`   |
| nRF52      | `P<port>_<pin>`  | `P0_13`  |
| AVR        | `P<port><n>`     | `PB5`    |
| SAM        | `P<port><nn>`    | `PA02`   |

### Tips

- **Start small.** You only need `[profile]`, `[normalization]`, and one
  `[[pins.groups]]` to get a working profile.
- **Capabilities are additive** with `add_capabilities` on individual pins.
  Use `capabilities` (without the `add_` prefix) to fully replace the set
  inherited from a group.
- **Regex patterns** use Python `re` syntax. Backslashes must be doubled in
  TOML (`\\d+`).
- **Test before using.** Run `profiles check my_mcu` to validate your profile,
  then generate output with `--verbose` to see which pins were normalised.
- **`schema_version = 1` is required.** Profiles without it are rejected
  with a clear error message.
- **Unknown keys are rejected.** Typos like `capabilties` (missing 'i') are
  caught immediately.

---

## Advanced: Python profile classes

For validation logic that cannot be expressed as data (e.g., complex
cross-pin checks), you can still subclass `MCUProfile` in Python.  Register
it programmatically:

```python
from tools.pinmapgen.profile_registry import registry
from tools.pinmapgen.mcu_profiles import MCUProfile

class MyCustomProfile(MCUProfile):
    ...

registry.register("my_mcu", MyCustomProfile)
```

Python profiles registered this way take priority over any TOML file with
the same name.
