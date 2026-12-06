# Troubleshooting

Common problems and fixes when using PinmapGen.

---

## Installation issues

### Python not found

```
'python' is not recognized as an internal or external command
```

- Install Python 3.11+ from <https://python.org>.
- Add Python to the system PATH during installation.
- On Windows, try `py` instead of `python`.

### Import errors

```
ModuleNotFoundError: No module named 'tools.pinmapgen'
```

- `python -m tools.pinmapgen.cli` must be run **from the repo root** (the
  folder containing `tools/`). `cd` there first — that fixes this error
  in almost every case.
- To run from any directory instead, install once in editable mode:
  `pip install -e .` from the repo root (this also adds the `pinmapgen`
  command).
- If you installed into a virtual environment, make sure it is activated.

### Virtual environment problems

```bash
# Recreate if corrupted
rm -rf .venv
python -m venv .venv
source .venv/bin/activate  # or .venv\Scripts\activate on Windows
pip install -e .
```

---

## CLI errors

### "CSV file not found"

- Check the path for typos.
- Use an absolute path if the relative one isn't resolving.
- Confirm the file exists: `ls hardware/exports/`.

### "No entries found for MCU reference"

The reference designator passed via `--mcu-ref` doesn't appear in the CSV.
The error message lists the reference designators the file *does* contain
— pick yours from that list. Matching is case-insensitive and ignores
surrounding whitespace, so `u1` finds `U1`; the usual real cause is `U1`
vs `IC1`.

### "CSV is missing required column(s)"

The parser needs `Net`, `Pin`, and `RefDes` (`Component` is optional).
Headers are matched case-insensitively, common aliases are accepted
(`Designator` → RefDes, `Net Name` → Net, `Part` → Component), the
delimiter (comma/semicolon/tab) is detected automatically, and Excel's
UTF-8 BOM is handled — so this error means the header row genuinely
lacks a recognizable Net, Pin, or RefDes column. The error message lists
the columns that were found.

- The easy fix: export with `fusion_addin/export_netlist.ulp`, which
  writes exactly the right format (works on Windows and macOS).
- For hand-made CSVs, rename the offending header to one of the accepted
  spellings.

### No output, or output that did not change

PinmapGen writes all files of a run together or none of them.

- Exit code 3 (`Validation FAILED ... No output files were written`): the
  messages above that line say why. Fix them, or rerun with
  `--allow-errors` to get inspectable (INVALID) files in
  `<out-root>/pinmapgen-invalid/`.
- Exit code 1: the input, profile or output directory could not be used
  (wrong `--mcu-ref`, unreadable file, read-only output file, another run
  in progress, …).
- If older files are still in the output folder after a failed run, they
  are from the **earlier** run. PinmapGen says so and leaves
  `pinmaps/LAST_RUN_FAILED.txt` next to them until a run succeeds.
- A pin you expected is missing from the firmware files: look at
  `connections` in `pinmaps/pinmap.json`. Supply, ground, USB and similar
  pins are listed there as `non_gpio` and are intentionally not constants.

See [diagnostics.md](diagnostics.md) for every code.

---

## Fusion ULP problems

### ULP not appearing in Fusion

- Confirm `PinmapGen.ulp` is in the Fusion ULP directory
  (`%APPDATA%\Autodesk\Autodesk Fusion 360\API\ULPs\` on Windows).
- Restart Fusion 360 after copying script files.
- Use **Automation → Run ULP… → Browse** to select the file manually.

### ULP fails to run

- Check for syntax errors in the Text Commands panel.
- Verify you are in the **Electronics** workspace, not the Design workspace.
- Try running `PinmapGen_Manual.ulp` as a fallback.

### Generated files not found after ULP run

- The output folder might be on the real Desktop, not the OneDrive-redirected
  Desktop. Check `C:\Users\<you>\Desktop`.
- Verify the output path shown in the ULP dialog before clicking Generate.

### Python / CLI errors from ULP

- Every ULP run writes `pinmapgen_log.txt` into the output folder with the
  CLI's full output — the failure dialog shows it, and it's the first thing
  to attach to a bug report.
- If the dialog says no log file was created, Python never started: ensure
  Python 3.11+ is installed and on PATH, and the PinmapGen repository path
  in the ULP matches the actual location.
- Run the equivalent CLI command manually to isolate the problem.

---

## Generated output issues

### MicroPython file won't import

```
SyntaxError: invalid syntax
```

- Open the file and check for obvious problems.
- Confirm Python 3.11+ was used for generation (older versions may produce
  incompatible output in edge cases).
- Regenerate the file from a clean CSV.

### Arduino header doesn't compile

```
error: 'PIN_XYZ' was not declared in this scope
```

- Check that `#include "pinmap_arduino.h"` uses the correct path.
- Verify the include path in your build system (e.g., `platformio.ini`
  `build_flags = -I firmware/include`).

### Pin numbers look wrong

- The emitters use the GPIO number, not the physical package pin number.
- Check the input side too: the CSV's `Pin` column must hold logical pin
  names (`GP15`, `GPIO4`, `PA0`). Many CAD exports put the physical *pad*
  number there, and pad 2 of an RP2040 is GPIO 0 — so a bare number is
  refused (`E202`) instead of being read as a GPIO number. Only pass
  `--allow-numeric-pins` if the column really holds GPIO numbers. The
  Fusion ULP exports symbol pin names for exactly this reason.
- Compare the generated output against `pinmaps/pinmap.json` and the MCU
  datasheet.

### Mermaid diagram not generated

- Pass `--mermaid` to the CLI.
- If the diagram is empty, there may be no nets to visualize for the given MCU
  reference.

---

## Validation messages

The most common messages. Each is printed with its code, e.g.
`ERROR [E301] Pin GP9 used by multiple nets: 'A' and 'B'`. **Errors** stop
the run (exit 3, no output written); **warnings** let it finish and only
stop it under `--strict`. The complete list is in
[diagnostics.md](diagnostics.md#diagnostic-codes).

### E301: "Pin ... used by multiple nets: '...' and '...'"

Two signals share one MCU pin — always a genuine conflict. Fix the
schematic or CSV.

### E201: "Pin '...' on net '...' is not a known <MCU> pin name; the connection was not mapped"

The pin column holds a name the MCU profile does not have. Use the MCU's
own pin name (`python -m tools.pinmapgen.cli profiles check <mcu>` lists
them). If it is a pin of the symbol that firmware does not need and
PinmapGen does not know, exclude it explicitly with `--ignore-pin NAME`.

### E205: "Pin name 'D13' ... is not accepted ... is an Arduino board label"

The pin column holds a board label (`D13`, `A0`, `LED1`, `SDA` on a SAMD
board) instead of the chip's pin name. Which pin a label stands for depends
on the board, so PinmapGen does not choose one. The message names the pin
on the reference board — "on the Arduino Uno D13 is PB5" — write that name
if your board is wired like the reference board, or the pin your board
really uses. Versions before 0.6.0 accepted these labels; the
[migration guide](releases/0.6.0/MIGRATION_GUIDE.md) lists what each one
used to mean.

### E206: "--ignore-pin was refused for pin '...'"

`--ignore-pin` named a pin that PinmapGen recognises as a GPIO of the MCU.
It only leaves out names it does *not* recognise. Remove the option; if the
signal really must not be in the pin map, disconnect it or rename the net
in the schematic so that the pin map and the schematic agree.

### E303: "The input describes U1 as '...', which names ..., but the selected profile is '...'"

The part's name says it is a different chip from the MCU type you chose.
Either `--mcu` is wrong, `--mcu-ref` points at the wrong part, or the part
is misnamed in the schematic — the message suggests which. There is no
option to skip this check; correct whichever of the three is wrong.

### E402: "The Arduino header ... cannot be generated for NRF52840"

PinmapGen has no verified Arduino pin numbers for nRF52840 boards. Run
again with `--no-arduino` (in the Fusion dialog, untick **Arduino**); the
MicroPython, Markdown, Mermaid and JSON outputs are generated as usual. In
Arduino code, use the pin names your board's core defines.

### N302: "... could not be checked against the schematic"

Not an error. The input does not contain a part number PinmapGen
recognises for the selected part (no `Component` column, or text such as
`U1` or a board name), so nothing confirmed that `--mcu` is right. Check it
yourself, or put the chip's part number in the component name.

### E202: "Pin '...' on net '...' is a bare number"

See [Pin numbers look wrong](#pin-numbers-look-wrong).

### E101 / E102 / E103: malformed CSV record

A row has an unbalanced double quote, more fields than the header, or no
net/pin. The message names the line. Before 0.6.0 such rows could be
dropped or merged silently; now the run stops.

### E401: "... has no Arduino pin number for <MCU>"

The Arduino header cannot represent that pin. Move the signal, or skip the
header with `--no-arduino`.

### W305: "Net '...' connects to N MCU pins (...)"

One net touches several MCU pins. The firmware files define `NET_1`,
`NET_2`, … (in pin order) and no plain `NET` constant. Fine for a
deliberately shared signal; otherwise check the routing.

### W306: "Potential lonely differential pair: '...' has no partner"

A pair-style net (`X_DP`, `X_P`, `CAN_H`, `USB_D+`, …) has no matching
partner net. Connect and name both halves. Active-low signals like
`RESET_N` or `CS_N` are deliberately *not* flagged.

### W301: "GPIOxx is a boot strapping pin" (and similar special-pin notes)

The pin has a special job on your chip (boot strapping, flash voltage,
default console, not bonded on your module, …). Double-check the pin is
safe for your signal or move it.

### W304: "... is input-only, but net role '...' implies an output"

The pin has no output driver (e.g. ESP32 GPIO34–39) and the net's name
suggests the MCU drives it. Move the signal to an output-capable pin.

### N201: "Bare number '...' on net '...' was interpreted as logical GPIO ..."

You passed `--allow-numeric-pins`, so plain numbers were read as GPIO
numbers, not package pad numbers. Verify one pin against the schematic.

### N301: "Net '...' is emitted as constant '...'"

The net's natural identifier was reserved (`SPI`, `MOSI`, `A0`, …) or
collided with another net, so the generated constant carries a suffix.
`identifiers` in `pinmap.json` lists the constant for every net.

### W501: "... exists but is not written by this run ..."

A generated file of a format you did not select this time (for example
`pinout.mmd` without `--mermaid`) is still in the output folder and
PinmapGen did not remove it, because it was edited or was not written by
PinmapGen. Delete it or generate that format again.

---

## Performance

### Slow generation on large netlists

- Mermaid is opt-in — simply omit `--mermaid` if the diagram isn't
  needed; `--no-micropython` / `--no-arduino` / `--no-markdown` skip the
  other formats.
- Split large CSVs into per-MCU files.
- Close other applications if running on limited RAM.

### File system issues

- Network drives and container-mounted volumes can be slow for file I/O. Use
  a local directory for `--out-root`.

---

## Getting help

### Self-service debugging

1. Rerun with `--verbose` to print normalization details.
2. Inspect `pinmaps/pinmap.json` → `diagnostics` and `connections`, or
   pass `--diagnostics-file run.json` (written even when the run fails).
3. Validate the input file manually (`head`, `wc -l`, text editor).
4. Test with a minimal CSV to isolate the problem.

### Reporting issues

Include the following in bug reports:

1. Python version (`python --version`)
2. OS (Windows 10/11, macOS, Ubuntu, etc.)
3. Full command line used
4. Complete error output (not just the summary)
5. Minimal CSV or `.sch` that reproduces the problem
