# FAQ

Frequently asked questions about PinmapGen.

---

## General

### What does PinmapGen do?

It reads netlist data exported from Fusion 360 Electronics (or EAGLE) and
generates firmware-ready pin definitions for MicroPython, Arduino, JSON,
Markdown, and Mermaid. MCU profiles normalize pin names and flag common design
issues.

### Which MCUs are supported?

13 built-in profiles: RP2040, RP2350, ESP32, ESP32-S3, ESP32-C3,
STM32G0, STM32F411, STM32H743, nRF52840, ATmega328P, ATmega2560,
ATSAMD21, and ATSAMD51 — run `--list-mcus` for the live list with
descriptions. Adding a new MCU means writing a small TOML file (no
code); see [extending.md](extending.md).

A profile describes the chip, not a development board: pin names must be
the chip's own (`PB5`, not `D13`), and the Arduino header is not available
for nRF52840 and ATSAMD51 because PinmapGen has no verified Arduino pin
numbers for boards with those chips.

### How does PinmapGen know I picked the right MCU?

Only from the part's name in the input (the `Component` column, or the
device name and value in an EAGLE schematic). If it contains another
chip's part number, the run stops; if it contains none that PinmapGen
recognises, you are told that the choice was not checked. It does not
inspect the package, the pin count or the pin names. See
[diagnostics.md](diagnostics.md#is-this-the-right-mcu-profile).

### Does it need internet access?

No. PinmapGen is stdlib-only and runs entirely offline.

### Can I use it commercially?

Non-commercial use is free: hobby projects, education and coursework,
academic research, and open-source projects where no money is made.
Commercial use — work by or for a business, paid client/consulting
work, or shipping it inside a paid product or service — requires a paid
commercial license from the author first. The [LICENSE](../LICENSE)
file has the exact category lists and the contact for licensing
inquiries; when in doubt whether your use counts as commercial, ask
before adopting it.

---

## Workflow

### ULP or CLI — which should I use?

- **ULP**: Best for designers who work inside Fusion and want one-click
  generation without touching the command line.
- **CLI**: Best for firmware engineers, CI pipelines, and anyone who already
  has a terminal-based workflow.

Both produce the same output.

### How do I update pin assignments after a schematic change?

Re-export the CSV (or rerun the ULP) and regenerate. The output files are
replaced as one complete set — there's no merge step, and a run that fails
leaves the previous files untouched (and flags them with
`pinmaps/LAST_RUN_FAILED.txt`). If you use the file watcher
(`tools.pinmapgen.watch`), regeneration happens automatically when the CSV
changes.

### Can I generate for more than one MCU from the same schematic?

Yes. Run the CLI once per MCU reference designator:

```bash
python -m tools.pinmapgen.cli --csv netlist.csv --mcu rp2040 --mcu-ref U1 --out-root out/rp2040
python -m tools.pinmapgen.cli --csv netlist.csv --mcu esp32  --mcu-ref U2 --out-root out/esp32
```

### What CSV columns does the parser expect?

`Net`, `Pin`, and `RefDes` are required; `Component` is optional. Column
order doesn't matter, extra columns are ignored, headers are matched
case-insensitively with common aliases (`Designator` → RefDes,
`Net Name` → Net), and comma/semicolon/tab delimiters are detected
automatically. The bundled `fusion_addin/export_netlist.ulp` writes this
format directly from a Fusion schematic (Windows and macOS).

### Can I use KiCad / Altium / other CAD tool exports?

Not directly. If you can produce a CSV with the three required columns
(`Net`, `Pin`, `RefDes`), the CLI will accept it. Native KiCad `.net` or Altium NetList support would require a
new parser module.

---

## Technical details

### What is the "canonical dict"?

The single data structure that all emitters consume. It looks like:

```python
{
    "mcu": "rp2040",
    "pins": { "I2C0_SDA": ["GP0"], ... },
    "differential_pairs": [ {"positive": "USB_DP", "negative": "USB_DM"} ],
    "metadata": { "total_nets": 12, "total_pins": 18, ... }
}
```

Parsers produce raw net data; `MCUProfile.create_canonical_pinmap()` normalizes
it into this shape; emitters read from it.

### How does role inference work?

`roles.py` matches net names against regex patterns. For example, a net named
`I2C0_SDA` is assigned the `I2C_SDA` role, which affects how it appears in
documentation and whether the emitter generates helper code.

### Are the outputs deterministic?

Yes, when you ask for it. Pin ordering and content are deterministic for
a given input, and passing `--reproducible` pins the header timestamps
(via `SOURCE_DATE_EPOCH`) so repeated runs are byte-identical — that's
how the committed examples and the CI drift check work. Without the
flag, only the timestamp lines differ between runs.

### How does validation work?

Each MCU profile defines pin capabilities (GPIO, ADC, PWM, etc.) and
constraints (input-only, strapping, boot). During `create_canonical_pinmap()`,
the profile checks every net assignment against these rules and emits warnings.
Warnings appear in CLI output and in the `metadata.validation_warnings` field
of `pinmap.json`.

### Why does `normalize.py` still have an `RP2040Profile` class?

It's a backward-compatibility shim from before the profile registry existed.
It now delegates to the same TOML profile the CLI uses
(`tools/pinmapgen/profiles/rp2040.toml`), so there is a single source of pin
data. Use `profile_registry.registry.get_profile(...)` for new work — the
shim is deprecated. It still ships in 0.6.0 and will be removed before
1.0.0 (no earlier than 0.8.0).

---

## Classroom and education

### How can I use PinmapGen in a lab setting?

1. Prepare template CSVs for each lab exercise.
2. Students modify pin assignments and run the CLI (or ULP).
3. Validation warnings give immediate feedback on design issues.
4. Generated `PINOUT.md` serves as a starting point for lab reports.

### What can I assess with PinmapGen outputs?

- Semantic net naming (descriptive names vs generic `GP0`, `NET1`)
- Appropriate pin selection (ADC-capable pins for analog, PWM for LEDs)
- Differential pair handling
- Documentation completeness

---

## Integration and automation

### How do I integrate with CI/CD?

Example GitHub Actions snippet (no install step — PinmapGen is
stdlib-only):

```yaml
- name: Validate the netlist
  run: >
    python -m tools.pinmapgen.cli
    --csv hardware/exports/sample_netlist.csv
    --mcu rp2040 --mcu-ref U1 --out-root generated --strict
```

Errors always fail the build (exit 3); `--strict` makes warnings fail it
too. A `git diff --exit-code` drift gate only works on generated outputs
that are committed to git (the root-level `pinmaps/` and `firmware/`
outputs are gitignored, so diffing them never fails).

### Can I customize the output formats?

Modify the emitter modules in `tools/pinmapgen/emit_*.py`. Each emitter is a
standalone function that accepts the canonical dict and an output path. You can
also create new emitters following the same pattern. See [extending.md](extending.md).

### How do I add support for a custom MCU?

1. Write a TOML profile (schema in `tools/pinmapgen/profiles/README.md`)
   and pass its directory with `--profile-dir`, or drop it into
   `tools/pinmapgen/profiles/` to make it built-in.
2. Validate with `python -m tools.pinmapgen.cli profiles check <mcu>`.
3. For behavior TOML can't express, subclass `MCUProfile` and register it
   via `profile_registry.registry.register(name, cls)`.
4. Add tests and a sample netlist.

Detailed walkthrough: [extending.md](extending.md).

---

## Troubleshooting

### Where can I get help?

- [Troubleshooting guide](troubleshooting.md)
- [GitHub Issues](https://github.com/zcohen-nerd/PinmapGen/issues)
- Sample projects in `examples/` for reference

### What should I include in a bug report?

1. Full CLI command
2. Complete traceback
3. Minimal CSV that reproduces the problem
4. OS and Python version
5. Expected vs actual behavior
