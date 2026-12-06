# Output Formats

Reference for every file PinmapGen generates. The excerpts below are from

```bash
python -m tools.pinmapgen.cli --csv hardware/exports/sample_netlist.csv \
  --mcu rp2040 --mcu-ref U1 --out-root out --mermaid --reproducible
```

| File | Written |
|------|---------|
| `pinmaps/pinmap.json` | always |
| `pinmaps/pinmap.manifest.json` | always (list of the files of this run) |
| `firmware/micropython/pinmap_micropython.py` | unless `--no-micropython` |
| `firmware/include/pinmap_arduino.h` | unless `--no-arduino` |
| `firmware/docs/PINOUT.md` | unless `--no-markdown` |
| `firmware/docs/pinout.mmd` | with `--mermaid` |

All files of one run are published together or not at all, and each carries
the same **generation id** in its header. See
[diagnostics.md](diagnostics.md#how-output-is-written) for how output is
written and what a failed run leaves behind.

---

## Provenance header

Every generated file starts with the same block (in the comment syntax of
its format):

```
Generator: PinmapGen 0.6.0
Generation: 7cc8a71bc4d39a62
Source: sample_netlist.csv (sha256 6a6db4a9f1f4b55f)
Profile: rp2040 (builtin, sha256 8c4d27db6db43a79)
MCU reference: U1
```

- **Generation** identifies the run; it is the `generation.id` of
  `pinmap.json` and of the manifest. Files with different ids were not
  produced together.
- **Source** is the input file's name and the first 16 hex digits of its
  SHA-256 (`pinmap.json` has the full digest). No directory is recorded.
- **Profile** is the MCU profile and the digest of its definition.

Text taken from the schematic or the command line (net names in comments,
the source file name, the MCU reference) is shown with quote characters,
backslashes, `*`, `<`, `>` and control characters replaced by `_`, so it
cannot end the comment it is printed in. `pinmap.json` always holds the
exact text.

---

## JSON

**File:** `pinmaps/pinmap.json` — **Schema:**
[`pinmap.schema.json`](pinmap.schema.json) (JSON Schema 2020-12)

The canonical machine-readable representation. All other formats are
derived from the same data.

### Structure (abridged)

```json
{
  "schema_version": "1.0",
  "mcu": "rp2040",
  "mcu_ref": "U1",
  "pins": {
    "BUTTON": ["GP5"],
    "I2C0_SCL": ["GP1"],
    "I2C0_SDA": ["GP0"]
  },
  "identifiers": {
    "BUTTON": "BUTTON",
    "I2C0_SCL": "I2C0_SCL",
    "I2C0_SDA": "I2C0_SDA"
  },
  "connections": [
    {"net": "BUTTON", "raw_pin": "GP5", "kind": "gpio", "pin": "GP5", "resolution": "exact"},
    {"net": "3V3", "raw_pin": "IOVDD", "kind": "non_gpio", "category": "supply"}
  ],
  "diagnostics": [],
  "differential_pairs": [{"positive": "RS485_P", "negative": "RS485_N"}],
  "bus_groups": {"I2C0": ["I2C0_SCL", "I2C0_SDA"]},
  "pin_roles": {
    "I2C0_SDA": {"role": "i2c.sda", "description": "I2C Serial Data (I2C0)", "bus_group": "I2C0"}
  },
  "metadata": {
    "accounting": {"connections": 14, "gpio": 14, "non_gpio": 0, "duplicate": 0, "ignored": 0, "rejected": 0},
    "diagnostic_counts": {"fatal": 0, "error": 0, "warning": 0, "notice": 0, "info": 0},
    "total_nets": 14,
    "total_pins": 14
  },
  "generated": {"generator": "PinmapGen", "version": "0.6.0", "timestamp": "1970-01-01T00:00:00+00:00"},
  "generation": {
    "id": "7cc8a71bc4d39a62", "valid": true, "status": "ok",
    "options": {"allow_errors": false, "allow_numeric_pins": false, "formats": ["json", "micropython", "arduino", "markdown", "mermaid"], "ignore_pins": []}
  },
  "source": {"format": "csv", "name": "sample_netlist.csv", "sha256": "…", "connectivity_sha256": "…"},
  "profile": {"name": "rp2040", "origin": "builtin", "sha256": "…"}
}
```

### Fields

| Field | Meaning |
|-------|---------|
| `schema_version` | Version of this contract (`MAJOR.MINOR`). Minor versions only add optional fields; ignore fields you do not know. |
| `pins` | Net → canonical MCU pins, in natural order (`GP2` before `GP10`). |
| `identifiers` | Net → the constant name used in the firmware files. A list (one name per pin, same order as `pins`) for a net on several pins. Use this instead of re-deriving names: a name can differ from the net when it was reserved (`SPI` → `SPI_PIN`) or collided. |
| `connections` | One entry for every connection of the MCU read from the input. `kind` is `gpio` (in `pins`), `non_gpio` (supply, ground, USB, crystal, … — recognised, not a firmware pin), `duplicate` (same connection stated twice), `ignored` (`--ignore-pin`) or `rejected` (an error). `metadata.accounting` holds the totals, which always add up. |
| `diagnostics` | Every message of the run about the input and the pin map, with code, severity and — where known — source line, net and pin. |
| `pin_roles`, `bus_groups`, `differential_pairs` | Inferred from **net names** (`I2C0_SDA`, `…_P`/`…_N`). A convenience, not electrical verification. |
| `metadata` | Counts and the profile's special-function tables. `accounting` holds the totals of `connections` by kind. `mcu_identity` records what the input says the selected part is and how that compares with the profile (`status`: `matched`, `mismatch`, `uncertain` or `not-established` — the last means the profile was **not** checked). `validation_errors`, `validation_warnings` and `dropped_pins` are older summaries of `diagnostics`, kept for existing consumers. |
| `generated` | Generator name and version, timestamp (the epoch under `--reproducible`). |
| `generation` | Run id, `valid` (false only for `--allow-errors` output), `status`, and the options that influence the result. |
| `source` | Input file name, format, SHA-256 of its bytes, and `connectivity_sha256` — a digest of the *meaning* of the input (the MCU's mapped and non-GPIO connections) that does not change with row order, column order, delimiter or quoting. |
| `profile` | MCU profile name, origin (`builtin` / `custom`) and digest. |

### Usage

```python
import json

with open("pinmaps/pinmap.json", encoding="utf-8") as f:
    pinmap = json.load(f)

if not pinmap["generation"]["valid"]:
    raise SystemExit("this pin map failed validation")

for net, pins in pinmap["pins"].items():
    print(f"{net}: {pins} -> {pinmap['identifiers'][net]}")
```

---

## Manifest

**File:** `pinmaps/pinmap.manifest.json`

```json
{
  "schema": "pinmapgen-manifest/1",
  "generator": {"name": "PinmapGen", "version": "0.6.0"},
  "generation": {"id": "7cc8a71bc4d39a62", "timestamp": "1970-01-01T00:00:00+00:00"},
  "files": {
    "firmware/include/pinmap_arduino.h": {"format": "arduino", "sha256": "…"},
    "pinmaps/pinmap.json": {"format": "json", "sha256": "…"}
  }
}
```

It is written last, so it only ever exists next to the complete set it
describes. PinmapGen uses it to recognise its own files from an earlier
run. Commit it together with the other generated files if you commit them.

---

## MicroPython

**File:** `firmware/micropython/pinmap_micropython.py`

Importable module with pin constants and helper functions.

```python
"""
Auto-generated MicroPython pinmap for RP2040.
Generated: 1970-01-01 00:00:00 UTC
Generator: PinmapGen 0.6.0
Generation: 7cc8a71bc4d39a62
Source: sample_netlist.csv (sha256 6a6db4a9f1f4b55f)
Profile: rp2040 (builtin, sha256 8c4d27db6db43a79)
MCU reference: U1
...
"""

from machine import Pin, I2C, PWM

# Inputs Pins
BUTTON = 5  # Push Button Input (GP5)

# I2C0 Pins
I2C0_SCL = 1  # I2C Serial Clock (I2C0) (GP1)
I2C0_SDA = 0  # I2C Serial Data (I2C0) (GP0)
```

RP2040, RP2350, ESP32 and nRF52840 pins are integers (`GP15` → `15`,
`GPIO4` → `4`). STM32, SAMD and AVR pins are strings (`"PA5"`); STM32
MicroPython accepts those by name. MicroPython does not run on AVR
(`W402`) — use `--no-micropython` there.

```python
from machine import Pin
from pinmap_micropython import BUTTON, setup_i2c0

button = Pin(BUTTON, Pin.IN, Pin.PULL_UP)
i2c = setup_i2c0()
```

---

## Arduino

**File:** `firmware/include/pinmap_arduino.h`

```c
#ifndef PINMAP_ARDUINO_RP2040_U1_H
#define PINMAP_ARDUINO_RP2040_U1_H

/*
 * Auto-generated Arduino pinmap for RP2040
 * Generated: 1970-01-01 00:00:00 UTC
 * Generator: PinmapGen 0.6.0
 * Generation: 7cc8a71bc4d39a62
 * Source: sample_netlist.csv (sha256 6a6db4a9f1f4b55f)
 * Profile: rp2040 (builtin, sha256 8c4d27db6db43a79)
 * MCU reference: U1
 * ...
 */

#include <Arduino.h>

// Inputs Pins
#define BUTTON 5  // Push Button Input

// I2C0 Pins
#define I2C0_SCL 1  // I2C Serial Clock (I2C0)
#define I2C0_SDA 0  // I2C Serial Data (I2C0)
...
#endif // PINMAP_ARDUINO_RP2040_U1_H
```

The include guard contains the MCU and its reference designator, so
headers for two MCUs of one board can be included together.

| MCU family | Value of a pin constant |
|------------|-------------------------|
| RP2040 / RP2350 / ESP32 | the GPIO number |
| STM32 | the core's pin name (`PA5`) |
| ATmega328P / ATmega2560 / ATSAMD21 | the Arduino pin number of the reference board (Uno / Mega 2560 / Zero), `A0`… for analog pins. The header names the board; on a board that numbers the chip differently the values are wrong |
| nRF52840 | none — no Arduino header is generated. Each nRF52840 board's Arduino core assigns its own pin numbers (the Nordic number of `P1.02`, 34, is not Arduino pin 34 on a Feather nRF52840), and PinmapGen has no verified table for any board. The run fails with `E402`; use `--no-arduino` |
| ATSAMD51 | none available — the run fails with `E401`; use `--no-arduino` |

A pin that has no value in this format is an error (`E401`) and nothing is
written. PinmapGen never substitutes a placeholder number.

```cpp
#include "pinmap_arduino.h"

void setup() {
    pinMode(BUTTON, INPUT_PULLUP);
    SETUP_I2C0(400000);   // helper macro generated for the I2C0 bus
}
```

### PlatformIO

```ini
[env:pico]
platform = raspberrypi
board = pico
framework = arduino
build_flags = -I firmware/include
```

---

## Nets on more than one pin

When one net is connected to several MCU pins (warning `W305`), the
firmware files define one constant per pin, numbered in natural pin order,
and **no** constant named after the net alone:

```c
// Multi-pin nets: one indexed constant per pin, no single constant for the net
#define EN_1 2  // net EN on GP2 (2 pins share this net)
#define EN_2 3  // net EN on GP3 (2 pins share this net)
```

The numbering does not depend on the order of rows in the input.

---

## Markdown

**File:** `firmware/docs/PINOUT.md`

Human-readable pinout for design reviews and lab handouts:

- provenance list (generator, generation id, source, profile, MCU reference)
- overview counts, and — when `--ignore-pin` left anything out — the list
  of those connections, so the document does not present a pin map as
  complete when it is not
- special-function pins in use
- single-ended pin table (net, pin, function, notes)
- multi-pin net table with the firmware constants, when there are any
- differential pair table
- short MicroPython and Arduino usage examples

---

## Mermaid

**File:** `firmware/docs/pinout.mmd` — only with `--mermaid`.

A `graph TB` diagram with one node per net and pin, grouped by function.

- GitHub renders Mermaid inside ```` ```mermaid ```` fenced blocks in
  Markdown files — paste the `.mmd` content into one (raw `.mmd` files
  are shown as plain text).
- VS Code with a Mermaid extension previews diagrams.

---

## Invalid artifacts (`--allow-errors`)

With `--allow-errors`, a pin map that failed validation is still written —
to `<out-root>/pinmapgen-invalid/`, never next to valid output — for
inspection only. Every file says so and is unusable as firmware input:

- `pinmap.json`: `"generation": {"valid": false, "status": "invalid"}`
- `pinmap_arduino.h`: begins with `#error "PinmapGen: INVALID ..."`
- `pinmap_micropython.py`: raises `RuntimeError` on import
- `PINOUT.md`, `pinout.mmd`: carry the INVALID notice at the top

Rejected connections appear in `connections` with `kind: "rejected"`; no
pin is made up for them.

The folder is never deleted automatically. A later successful run leaves
it as it is and says on the console that it holds an earlier run's invalid
files; its own files carry a different generation id and source digest.
Delete it when you are done, and keep it out of include paths and version
control. Retention policy: [diagnostics.md](diagnostics.md#files-kept-from-a-failed-run-pinmapgen-invalid).

---

## Consistency between formats

All formats are generated from the same canonical data in one run and
published together, so within one generation they agree. To check a set
you were handed, compare the `Generation:` line of each file with
`generation.id` in `pinmap.json`, or the files' SHA-256 with the manifest.

## Customization

The constant names come from `tools/pinmapgen/naming.py`
(`sanitize_net_name`, `identifier_map`); the per-format layout from the
`emit_*.py` modules. See [extending.md](extending.md) for adding an MCU
profile.
