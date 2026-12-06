# PinmapGen — from Fusion 360 schematic to working code

[![License: Custom](https://img.shields.io/badge/License-PinmapGen%20Community-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://python.org)
[![CI/CD](https://img.shields.io/github/actions/workflow/status/zcohen-nerd/PinmapGen/build-test.yml?branch=main&label=CI%2FCD)](https://github.com/zcohen-nerd/PinmapGen/actions)
[![Issues](https://img.shields.io/github/issues/zcohen-nerd/PinmapGen)](https://github.com/zcohen-nerd/PinmapGen/issues)

You've drawn your circuit in Fusion 360 Electronics. Now someone has to look
at the schematic and carefully type out which pin the LED is on, which pins
the sensor uses, and so on — and re-do it every time the design changes. One
typo and the firmware talks to the wrong pin.

**PinmapGen does that step for you.** It reads your schematic and writes the
pin definitions automatically:

```
Your schematic says:          PinmapGen writes for you:
─────────────────────         ─────────────────────────────
LED_STATUS  → pin GP15   →    LED_STATUS = 15        (MicroPython)
BUTTON_1    → pin GP5    →    #define BUTTON_1 5     (Arduino)
                              ...plus a readable pinout document
```

It also **checks your design** while it works — it warns you if two signals
share a pin, if you used a special pin (like a boot or debug pin) by
accident, or if a USB data pair is missing its partner.

---

## What you get

Every time you run PinmapGen, it creates a folder containing:

| File | What it's for |
|------|---------------|
| `pinmap_micropython.py` | Drop onto your board — pin names ready to use in MicroPython |
| `pinmap_arduino.h` | Include in your Arduino / PlatformIO project |
| `PINOUT.md` | A human-readable table of every pin — great for sharing with your team |
| `pinout.mmd` | A wiring diagram you can view with any Mermaid viewer |
| `pinmap.json` | Machine-readable data, for scripts and automation |

---

## Quick start (first success)

The fastest way to see PinmapGen work — no Fusion, no install:

1. **Get the code** — [Download ZIP](https://github.com/zcohen-nerd/PinmapGen/archive/refs/heads/main.zip)
   or `git clone https://github.com/zcohen-nerd/PinmapGen.git`, then open a
   terminal in the folder. (Tagged versions are on the
   [Releases page](https://github.com/zcohen-nerd/PinmapGen/releases).)
2. **Supported input** — a CSV netlist with `Net`, `Pin`, `RefDes` columns
   (`Component` optional). A ready-made one ships in the repo.
3. **Run it** against the bundled example:

   ```bash
   python -m tools.pinmapgen.cli --csv examples/simple_led/netlist.csv \
     --mcu rp2040 --mcu-ref U1 --out-root out --mermaid
   ```

   Python 3.11+ is the only requirement — PinmapGen is standard-library only,
   nothing to `pip install`.
4. **Expected outputs** — `out/` now contains `pinmaps/pinmap.json`,
   `firmware/micropython/pinmap_micropython.py`,
   `firmware/include/pinmap_arduino.h`, `firmware/docs/PINOUT.md`, and
   `firmware/docs/pinout.mmd`.
5. **Errors and warnings** — PinmapGen either writes a pin map that
   matches the netlist or fails and writes nothing. **Errors** (a pin name
   it does not recognise, a pin on two nets, a damaged CSV row, …) stop the
   run with exit code 3. **Warnings** (strapping pins, a net on several
   pins, …) are printed and recorded in `pinmap.json`, and the files are
   still written; add `--strict` to make warnings stop the run too (good
   for CI). Details: [docs/diagnostics.md](docs/diagnostics.md).
6. **See a full example** — [`examples/simple_led/`](examples/simple_led/) has
   the input and every generated file committed, so you can diff your `out/`
   against it.

The guided Fusion (Electronics workspace) workflow is below.

---

## What you'll need

1. **Windows PC** with **Fusion 360** (the Electronics workspace).
   *On Mac or Linux? The [command line](#using-the-command-line) works there too.*
2. **Python 3.11 or newer** — a free download, installed once (steps below).
3. **This project's files** — also a one-time download.

No programming experience needed for the Fusion workflow.

---

## One-time setup (about 10 minutes)

### Step 1 — Install Python

1. Go to [python.org/downloads](https://www.python.org/downloads/) and click
   the big **Download Python** button.
2. Run the installer. **Important:** on the first screen, tick the box that
   says **"Add python.exe to PATH"** before clicking Install. (If you miss
   it, just run the installer again — it's the checkbox at the bottom.)
3. That's it. You never have to touch Python directly — Fusion will use it
   behind the scenes.

### Step 2 — Download PinmapGen

1. On this page, click the green **`<> Code`** button (top right), then
   **Download ZIP**.
2. Right-click the downloaded ZIP → **Extract All**.
3. Put the extracted `PinmapGen` folder somewhere easy to find and permanent,
   for example `Documents\PinmapGen`. **Remember this location** — you'll
   point Fusion at it in Step 4.

*(If you're comfortable with git: `git clone https://github.com/zcohen-nerd/PinmapGen.git` does the same thing.)*

### Step 3 — Install the ULP into Fusion

A ULP is a small script that runs inside Fusion's Electronics workspace.

1. Open File Explorer, click in the address bar, paste this, and press Enter:
   ```
   %APPDATA%\Autodesk\Autodesk Fusion 360\API\ULPs
   ```
2. Copy `PinmapGen.ulp` from the `fusion_addin` folder of your PinmapGen
   download into that window.
3. Restart Fusion 360.

### Step 4 — First run

1. Open your design in the **Electronics** workspace (schematic view).
2. Go to **Automation → Run ULP** and pick **PinmapGen**.
3. In the dialog:
   - **PinmapGen repository** — enter the folder from Step 2, e.g.
     `C:\Users\YourName\Documents\PinmapGen`. You only do this once; it's
     remembered for next time.
   - **MCU Type** — click the button for your chip (RP2040 for a Pico,
     ATmega328P for an Uno, and so on — see the [chip list](#supported-chips)).
   - **MCU Reference** — the name of your microcontroller in the schematic,
     usually `U1`. Not sure? Click your MCU in the schematic and check its
     name, or use the **Analyze** button in the dialog.
   - **Output directory** — where the generated files should go (a sensible
     default is filled in).
4. Click **Generate Pinmap**. When it finishes, the output folder opens in
   File Explorer with your files ready to use.

From now on, whenever the schematic changes, just run the ULP again —
everything is remembered, so it's two clicks.

---

## Using the generated files

**MicroPython** (Raspberry Pi Pico and similar): copy
`pinmap_micropython.py` onto your board alongside your code, then:

```python
from pinmap_micropython import *
from machine import Pin

led = Pin(LED_STATUS, Pin.OUT)   # no pin numbers to look up — just names
led.on()
```

**Arduino / PlatformIO**: copy `pinmap_arduino.h` into your sketch or
project's include folder, then:

```cpp
#include "pinmap_arduino.h"

void setup() {
  pinMode(LED_STATUS, OUTPUT);
  digitalWrite(LED_STATUS, HIGH);
}
```

**For your team**: `PINOUT.md` is a plain document listing every net, its
pin, and any warnings — perfect to attach to a design review.

Read about every output in [docs/output-formats.md](docs/output-formats.md).

---

## Supported chips

PinmapGen knows the pin rules for 13 microcontrollers out of the box:

| If your board is a… | Choose this MCU type |
|---------------------|----------------------|
| Raspberry Pi Pico / Pico W | `rp2040` |
| Raspberry Pi Pico 2 | `rp2350` |
| ESP32 dev board (WROOM) | `esp32` |
| ESP32-S3 board | `esp32s3` |
| ESP32-C3 board | `esp32c3` |
| STM32 Nucleo / custom STM32G0 | `stm32g0` |
| "BlackPill" (STM32F411) | `stm32f411` |
| STM32H743 board | `stm32h743` |
| nRF52840 (Feather nRF52840, DK) | `nrf52840` (no Arduino header — see [known limits](#current-status--known-limits)) |
| Arduino Uno / Nano | `atmega328p` |
| Arduino Mega 2560 | `atmega2560` |
| Arduino Zero / Adafruit M0 | `atsamd21` |
| Adafruit M4 boards | `atsamd51` |

The MCU type describes the **chip**, not the board around it. Pin names in
your schematic must be the chip's own (`PB5`, `PA17`, `P0.13`): board labels
such as `D13`, `A0` or `LED1` are refused, and the message tells you which
pin that label is on the reference board (error `E205`).

PinmapGen also checks the MCU type against what the schematic says the part
is. If the part is called `ESP32-WROOM-32E` and you chose `rp2040`, the run
stops (error `E303`). If the part's name does not contain a part number
PinmapGen recognises, it says that the choice was not checked (notice
`N302`) and carries on.

Using a chip that isn't listed? You can add one by writing a small text file —
no programming required. See [docs/extending.md](docs/extending.md).

---

## When something goes wrong

**"No entries found for MCU reference 'U1'"** — the reference name doesn't
match your schematic. The error lists the reference designators the export
*does* contain — click your microcontroller in Fusion and check its name
(it might be `IC1` or `U2`), then enter that instead.

**"Python not found"** — Python isn't installed, or the "Add to PATH" box
wasn't ticked. Re-run the Python installer from Step 1 and tick the box.

**The ULP doesn't appear in Fusion** — make sure `PinmapGen.ulp` is in the
ULPs folder from Step 3, then restart Fusion completely.

**"does not look like the PinmapGen repository"** — the repository path in
the dialog should point at the folder that contains `tools` and `README.md`
(if you extracted a ZIP, watch out for a doubled folder like
`PinmapGen-main\PinmapGen-main`).

**Warnings about strapping / boot / debug pins** — not errors! PinmapGen is
telling you a pin has a special job on your chip. Double-check those pins
are safe to use for your signal, or move the signal to another pin.

**Anything else from the ULP** — every run writes `pinmapgen_log.txt` into
the output folder with the full details, and the result dialog shows it
when something needs your attention. That file is the first thing to
attach to a bug report.

More answers: [docs/troubleshooting.md](docs/troubleshooting.md) and
[docs/faq.md](docs/faq.md).

---

## Using the command line

If you're comfortable in a terminal (or you're on Mac/Linux), you can skip
the main ULP entirely. To get the input CSV:

- **From Fusion 360** (Windows *or* macOS): run the bundled
  `fusion_addin/export_netlist.ulp` — it only writes the CSV (no Windows
  tooling involved), so it's the Mac-friendly path: export in Fusion,
  then run the CLI in Terminal.
- **By hand or from another tool**: any CSV with `Net`, `Pin`, and
  `RefDes` columns works (`Component` is optional; headers are matched
  case-insensitively and common aliases like `Designator` are accepted;
  comma, semicolon, or tab delimited).

Then from the PinmapGen folder:

> **The `Pin` column must hold the chip's logical pin name** (`GP15`,
> `GPIO4`, `PA0`) — not the physical package pad number. A bare number like
> `2` is refused (error `E202`), because PinmapGen cannot tell GPIO 2 from
> package pad 2 — and pad 2 of an RP2040 is actually GPIO 0. If your
> column really holds logical GPIO numbers, pass `--allow-numeric-pins`.
> A separate `Pad` / `Pin Number` column is fine: it is recorded but never
> used to choose the GPIO.

```bash
python -m tools.pinmapgen.cli --csv my_netlist.csv --mcu rp2040 --mcu-ref U1 --out-root output --mermaid
```

Handy extras:

```bash
python -m tools.pinmapgen.cli --list-mcus     # see every supported chip
python -m tools.pinmapgen.cli ... --strict    # warnings stop the run too (exit code 3, nothing written) — great for CI
python -m tools.pinmapgen.cli ... --diagnostics-file run.json   # machine-readable report of the run
python -m tools.pinmapgen.watch hardware/exports/   # auto-regenerate whenever a CSV changes
```

Tip for Windows: open the PinmapGen folder in File Explorer, click the
address bar, type `cmd`, and press Enter — that opens a terminal already in
the right place.

Exit codes: `0` generated, `1` fatal error, `2` wrong command line,
`3` validation failed (nothing written). Full reference:
[docs/usage.md](docs/usage.md); errors, warnings and failure behaviour:
[docs/diagnostics.md](docs/diagnostics.md). Team workflows and CI
recipes: [docs/workflows.md](docs/workflows.md).

---

## Examples

Three complete worked examples live in [`examples/`](examples/) — each has
the input netlist and every generated file, so you can see exactly what you'll
get before installing anything:

- [`simple_led`](examples/simple_led/) — LEDs and buttons (beginner)
- [`sensor_hub`](examples/sensor_hub/) — I²C/SPI sensors (intermediate)
- [`communication_module`](examples/communication_module/) — UART/CAN/USB (advanced)

---

## Current status & known limits

- **Maturity:** early / alpha (0.x). The test suite and example-drift
  checks run on every push across Linux / Windows / macOS and Python
  3.11–3.14. What changed in each version is in
  [CHANGELOG.md](CHANGELOG.md); upgrading from 0.5.x is covered by the
  [0.6.0 migration guide](docs/releases/0.6.0/MIGRATION_GUIDE.md). Check the
  [Releases page](https://github.com/zcohen-nerd/PinmapGen/releases) for tagged
  builds; if a tag and `pyproject.toml` disagree, `main` is the source of truth
  and the CLI's `--version` reports the packaged value.
- **Supported Fusion Electronics:** the bundled scripts are **ULPs** (the
  EAGLE-heritage scripting mechanism Autodesk Fusion's Electronics workspace
  still runs via **Automation → Run ULP**). There is no version lock — they are
  developed against current Fusion. `export_netlist.ulp` (the CSV export) works
  on Windows and macOS; the full `PinmapGen.ulp` shells out to a
  system-installed Python, so it is effectively Windows-first (the CLI covers
  macOS/Linux). Continued ULP support is Autodesk's decision, not this
  project's — the CLI path is the stable long-term interface.
- **Input:** CSV (`Net`, `Pin`, `RefDes`; `Component` optional) and legacy
  EAGLE `.sch`. No native KiCad `.net` / Altium parser — export a CSV instead.
- **Coverage:** 13 built-in MCU profiles (`--list-mcus`); others via a TOML
  file, no code (`docs/extending.md`).
- **Not** a schematic checker or DRC tool — it validates *pin assignment*
  (conflicts, roles, special pins), not electrical correctness. Each run
  replaces the generated files as one complete set (or leaves them
  untouched if it fails); there is no merge step, so do not hand-edit them.
- **RP2350:** one profile covers both packages (RP2350A and RP2350B) and
  does not check which one you have; `ADC0`–`ADC7` are refused as pin names
  because they mean different pins on the two packages. Name the GPIO.
- **Arduino output** needs a pin-number table for the MCU. ATSAMD51 has
  none (`E401`) and **nRF52840 has none either** (`E402`): Arduino pin
  numbers on nRF52840 boards come from each board's own table, and
  PinmapGen has no verified table for any of them, so it writes no Arduino
  header for that chip rather than numbers that are wrong on your board.
  Use `--no-arduino` for both; the other formats are unaffected. For
  ATmega328P, ATmega2560 and ATSAMD21 the numbers are those of the Arduino
  Uno, Mega 2560 and Zero — the header says so — and are wrong for a board
  that numbers the same chip differently.
- **Board labels are not pin names.** `D13`, `A0`, `LED1` and the like are
  refused (`E205`); see the [migration
  guide](docs/releases/0.6.0/MIGRATION_GUIDE.md) for the former mappings.
- **The MCU check is only as good as the part's name.** It recognises
  manufacturer part numbers in the `Component` column (or the EAGLE device
  name and value). It does not compare packages or pin counts.
- `normalize.py`'s `RP2040Profile` shim is deprecated; it still ships in
  0.6.0 and will be removed before 1.0.0 (no earlier than 0.8.0). Use
  `profile_registry` for new code.

---

Where the project is heading, release by release, is in
[docs/ROADMAP.md](docs/ROADMAP.md).

---

## Contributing

Bug reports and pull requests are welcome — start with
[CONTRIBUTING.md](CONTRIBUTING.md). Run the test suite with
`python -m unittest discover -s tests` before submitting (no extra
packages needed).

---

## License

PinmapGen is released under the **PinmapGen Community License**:

- **Free** for personal projects, education, and open source
- **Commercial license required** for business use, client work, and
  commercial products

See [LICENSE](LICENSE) for the complete terms.
