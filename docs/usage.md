# Usage Guide

Detailed CLI usage, ULP workflow, and integration patterns.

---

## CLI basics

### Minimal invocation

```bash
python -m tools.pinmapgen.cli \
  --csv hardware/exports/sample_netlist.csv \
  --mcu rp2040 \
  --mcu-ref U1 \
  --out-root .
```

### Full option reference

```bash
python -m tools.pinmapgen.cli [OPTIONS]

Required:
  --sch PATH | --csv PATH     Input schematic or CSV file
  --mcu NAME                  MCU profile (13 built-in — use --list-mcus)
  --mcu-ref TEXT              Reference designator (e.g., U1)

Optional:
  --out-root PATH             Output directory (default: current dir)
  --mermaid                   Also generate Mermaid diagram
  --no-micropython            Skip the MicroPython output
  --no-arduino                Skip the Arduino header output
  --no-markdown               Skip the Markdown PINOUT output
                              (pinmap.json is always written)
  --verbose, -v               Print normalization summary
  --strict                    Warnings block too: exit 3 and write
                              nothing if the run produced any WARNING
                              (errors always block; recommended for CI)
  --allow-errors              Debugging aid: with errors, still write the
                              files, labelled INVALID, into
                              <out-root>/pinmapgen-invalid/ (exit 3)
  --allow-numeric-pins        Accept bare numbers in the pin column as
                              logical GPIO numbers
  --ignore-pin NAME           Leave this MCU symbol pin out (repeatable);
                              whole name only, and never a GPIO
  --diagnostics-file PATH     Write a JSON report of the run
  --profile-dir PATH          Additional directory with custom TOML profiles
  --reproducible              Fixed timestamps for reproducible builds
  --log-file PATH             Mirror all console output (status, warnings,
                              errors) to a file — used by the Fusion ULP
  --list-mcus                 List every available MCU profile and exit
  --version                   Print the PinmapGen version and exit

Exit status:
  0  outputs generated        1  fatal error (input/profile/output dir)
  2  command-line usage       3  validation failed - nothing written

Subcommands:
  profiles list [--profile-dir DIR]          Table of available profiles
  profiles check <name> [--profile-dir DIR]  Validate and inspect one profile
```

### Examples by MCU

```bash
# RP2040
python -m tools.pinmapgen.cli --csv hardware/exports/sample_netlist.csv --mcu rp2040 --mcu-ref U1 --out-root . --mermaid -v

# STM32G0
python -m tools.pinmapgen.cli --csv hardware/exports/stm32g0_netlist.csv --mcu stm32g0 --mcu-ref U1 --out-root .

# ESP32
python -m tools.pinmapgen.cli --csv hardware/exports/esp32_netlist.csv --mcu esp32 --mcu-ref U1 --out-root . --mermaid
```

**Getting a netlist CSV:** run `fusion_addin/export_netlist.ulp` from
Fusion's **Automation → Run ULP** — it only writes the CSV, works on
Windows *and* macOS, and produces exactly this format. (Fusion's built-in
File → Export → Netlist does **not**.) Any hand-written or tool-generated
CSV also works:

- Required columns: `Net`, `Pin`, `RefDes` — `Component` is optional and
  extra columns are ignored.
- `Component` is worth having: PinmapGen looks in it for the part number
  of the MCU and compares it with `--mcu`. A different device is an error
  (`E303`); a related one without its own profile is a warning (`W307`);
  text without a part number, or no column at all, is a notice that the
  profile was not checked (`N302`). Details:
  [diagnostics.md](diagnostics.md#is-this-the-right-mcu-profile).
- Headers are matched case-insensitively, and common aliases are accepted
  (`Designator` → RefDes, `Net Name` → Net, `Part` → Component).
- Comma, semicolon (European Excel), and tab delimiters are detected
  automatically, and an Excel `sep=;` first line is honoured. UTF-8 with
  or without BOM; UTF-16 only with a byte-order mark. Anything else is
  refused rather than guessed.
- The `Pin` column must hold the chip's **logical pin name** (`GP15`,
  `GPIO4`, `PA0`), not the physical package pad number. A bare number
  like `2` is an error (`E202`) unless you pass `--allow-numeric-pins`.
- Board labels are not pin names. `D13`, `A0`, `SDA` on a SAMD board,
  `LED1` and similar are refused (`E205`), because the pin they stand for
  depends on the board; the message names the pin on the reference board
  (for example "on the Arduino Uno D13 is PB5"). A symbol pin written
  `PB5/D13` is fine: it states the port pin.
- A `Pad` / `Pin Number` column may be present as well; it is recorded in
  `pinmap.json` and never used to choose the GPIO. A file that has *only*
  a pad column is refused (`F005`).
- Supply, ground, USB, crystal and similar pins of the MCU symbol are
  recognised and accounted for as non-GPIO pins; they need no special
  handling. A symbol pin PinmapGen does not know can be excluded with
  `--ignore-pin NAME` — the whole name, no wildcards, and never a pin
  PinmapGen recognises as a GPIO (`E206`). See
  [diagnostics.md](diagnostics.md#leaving-a-pin-out---ignore-pin).
- A damaged row (unbalanced quote, too many fields, missing net or pin
  for the selected MCU) is an error naming the line.

### EAGLE schematic input

```bash
python -m tools.pinmapgen.cli --sch hardware/exports/sample_schematic.sch --mcu rp2040 --mcu-ref U1 --out-root .
```

---

## File watcher

The watcher polls a directory for CSV changes and regenerates outputs
automatically.

```bash
python -m tools.pinmapgen.watch hardware/exports/ --interval 1.0 --mermaid
```

The watcher accepts the same `--mcu` names as the CLI (all 13 built-in
profiles) plus `--profile-dir` for custom TOML profiles. A single watcher
run uses one MCU profile for every file it watches — if a directory mixes
netlists for different MCUs, point the watcher at a single file instead:

```bash
python -m tools.pinmapgen.watch hardware/exports/sample_netlist.csv --mcu rp2040
```

Useful during active schematic iteration or in classroom labs where students
save CSV files to a shared folder.

---

## ULP workflow

### Installation

Copy `PinmapGen.ulp` to Fusion's ULP directory:

```powershell
Copy-Item fusion_addin/PinmapGen.ulp "$env:APPDATA\Autodesk\Autodesk Fusion 360\API\ULPs\"
```

### Running

1. Open your schematic in the **Electronics** workspace.
2. **Automation → Run ULP → PinmapGen**.
3. Set project name, MCU type, MCU reference, and output directory.
4. Click **Generate Pinmaps**.

The ULP reads the schematic object model directly — no manual CSV export is
needed. It writes a temporary CSV, invokes the CLI, and opens the output
folder.

Every run also writes `pinmapgen_log.txt` into the output folder with the
CLI's full output. The ULP reads the CLI's exit code and status line: a
clean run shows a plain success message; a run with warnings or notices
shows the log for review; a validation failure or fatal error says that
**no pin map was generated** and shows the log.

### Preview mode

Click **Preview** before generating to see a summary of detected components,
nets, and which files will be created.

### Settings persistence

The ULP remembers your last-used MCU type, output directory, and format
selections between runs.

See [ULP_GUIDE.md](../fusion_addin/ULP_GUIDE.md) for screenshots and
troubleshooting.

---

## VS Code tasks

Three tasks are configured in `.vscode/tasks.json`:

| Task | What it does |
|------|-------------|
| Generate Pinmap | Runs CLI on `hardware/exports/sample_netlist.csv` with RP2040 |
| Watch Pinmap | Starts the file watcher on `hardware/exports/` |
| Test PinmapGen CLI | Runs `--help` to verify the CLI is available |

Launch via **Ctrl+Shift+P → Tasks: Run Task**.

---

## Team workflows

### Designer → firmware handoff

1. Designer exports or generates pinmaps (ULP or CLI).
2. Package `pinmaps/` and `firmware/` into the repo or a ZIP.
3. Include any validation warnings from the CLI output.
4. Firmware engineer imports the generated constants into their project.

### Multi-board product family

Maintain one CSV per board variant and generate into separate output
directories:

```bash
python -m tools.pinmapgen.cli --csv boards/rev_a/netlist.csv --mcu rp2040 --mcu-ref U1 --out-root build/rev_a
python -m tools.pinmapgen.cli --csv boards/rev_b/netlist.csv --mcu rp2040 --mcu-ref U1 --out-root build/rev_b
```

Firmware can use `#ifdef` or build-system variables to select the right header.

### Code review checklist for pin changes

**Hardware reviewer:**
- Semantic net names used (not bare `GP0`, `GPIO1`)
- Differential pairs correctly wired
- Power/ground nets excluded from GPIO
- Pin capabilities match signal requirements

**Firmware reviewer:**
- Generated constants compile without errors
- Pin changes don't break existing drivers
- Tested on hardware

---

## Classroom usage

### Lab setup

1. Prepare template CSVs for each exercise.
2. Start the watcher in a terminal so students get instant feedback.
3. Provide printed excerpts from `firmware/docs/PINOUT.md` for wiring checks.

### Assessment ideas

- Semantic naming (descriptive vs generic)
- Pin capability matching (ADC for sensors, PWM for LEDs)
- Proper differential pair usage
- Documentation completeness

---

## CI/CD integration

### GitHub Actions

```yaml
name: Validate Pinmaps
on: [push, pull_request]
jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
    - uses: actions/checkout@v4
    - uses: actions/setup-python@v5
      with:
        python-version: '3.11'
    # PinmapGen is stdlib-only — no install step needed when running
    # from the repo root.
    - run: >
        python -m tools.pinmapgen.cli
        --csv hardware/exports/sample_netlist.csv
        --mcu rp2040 --mcu-ref U1 --out-root generated --strict
```

Errors always fail the build (exit 3); `--strict` makes warnings fail it too.
To also catch drift in **committed** generated outputs, regenerate them
with `--reproducible` into their committed location and then
`git diff --exit-code -- <that path>` — the path must be tracked by git.
(The root-level `pinmaps/` and `firmware/` outputs are gitignored, so
diffing those never fails and gates nothing; this repo's own workflow
diffs the committed `examples/` outputs instead.)

### Pre-commit hook

```bash
bash .githooks/install-hooks.sh   # Linux/macOS
pwsh -File .githooks/install-hooks.ps1  # Windows
```

The hook validates staged `hardware/exports/*.csv` netlists by running
the generator against them in a temporary directory - a broken netlist
blocks the commit. It never writes or stages outputs itself.

---

## PlatformIO integration

Add the generated Arduino header to your include path:

```ini
[env:rp2040]
platform = raspberrypi
board = pico
framework = arduino
build_flags = -I firmware/include
```

Then `#include "pinmap_arduino.h"` in your source files.

---

## Best practices

### Net naming

- Use descriptive names: `TEMP_SENSOR`, `I2C0_SDA`, `LED_STATUS`
- Avoid autogenerated labels: `N$1`, `NetR1_1`
- Keep bus members consistent: `UART0_TX` / `UART0_RX`

### MCU references

- Standardize across your team (always `U1` for the main MCU, for example).
- Update the schematic if Fusion defaults to `IC1` or `U?`.

### Output management

```
project/
├── hardware/exports/netlist.csv
├── firmware/
│   ├── include/pinmap_arduino.h
│   ├── micropython/pinmap_micropython.py
│   └── docs/
│       ├── PINOUT.md
│       └── pinout.mmd
└── pinmaps/pinmap.json
```

Commit generated files if your team expects firmware developers to track diffs.
Use separate output folders per board revision when managing variants.
