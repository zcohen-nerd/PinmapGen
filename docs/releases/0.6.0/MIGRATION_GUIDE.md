# Migrating from PinmapGen 0.5.x to 0.6.0

0.6.0 changes one rule: **PinmapGen either writes a pin map that matches
your schematic export, or it stops, says why, and writes nothing.** Earlier
versions could drop a connection or guess a pin and still report success.

If your netlists are clean, you will see new header lines in the generated
files and nothing else. If a run that used to "work" now stops, the message
points at something 0.5.x was silently getting wrong.

This guide lists every change that can affect an existing setup, in the
order you are likely to meet them. Full reference:
[docs/diagnostics.md](../../diagnostics.md) and
[docs/output-formats.md](../../output-formats.md).

## 1. Check your scripts and CI first

### Exit codes

| Situation | 0.5.2 | 0.6.0 |
|-----------|-------|-------|
| Pin map generated | 0 | 0 |
| Pin map has errors, no `--strict` | **0** (files written) | **3** (nothing written) |
| Pin map has errors, `--strict` | 2 | **3** |
| Pin map has warnings, `--strict` | 0 | **3** |
| Input / profile / output-directory problem | 1 | 1 |
| Unknown `--mcu` name | 2 | **1** |
| Invalid command line | 2 | 2 |

What to do:

- A script that treats "non-zero" as failure keeps working.
- A script that tested for exit code **2** to detect a bad pin map must
  test for **3**. Code 2 now means only "the command line is wrong".
- `--strict` used to mean "errors fail the run". Errors now always fail the
  run; `--strict` means "warnings fail the run too". If you used `--strict`
  only to get a failing exit code on errors, you can drop it. Keep it in CI
  if you want warnings reviewed before they reach `main`.

### Do not parse the message text

Messages now have one form:

```
ERROR [E201] line 8: Pin 'ZZ9' on net 'BAD' is not a pin of RP2040. Hint: ...
```

If a script searched the output for words like `Warning:` or `error`, use
one of these instead — they are stable:

- the exit code;
- the last line of standard output:
  `PINMAPGEN-STATUS: result=validation-failed exit=3 fatal=0 errors=1 warnings=0 notices=0 outputs=unchanged`
- `--diagnostics-file run.json`, a JSON report written on success and on
  failure.

## 2. Inputs that are now refused

Each of these was accepted by 0.5.x and produced a pin map that could be
wrong. Each now stops the run with exit code 3 unless noted.

### A bare number in the pin column — `E202`

`LED,4,RP2040,U1` used to be read as GPIO 4. A number in a netlist export is
usually the **package pad**, and pad 4 is not GPIO 4.

- Best fix: export the symbol's pin **name** (`GP4`, `GPIO4`, `PA4`).
- If your pin column really holds logical GPIO numbers, add
  `--allow-numeric-pins`. The run then succeeds with notice `N201`, and the
  choice is recorded in `pinmap.json`.
- On MCUs whose pins are not numbered (STM32, AVR, SAM: `PA5`), a bare
  number is always an error (`E203`).
- A file that has a pad-number column and **no** pin-name column is refused
  outright (`F005`, exit 1).

### Pin names PinmapGen does not know — `E201`

Seven profiles had a rule that turned any letter-plus-number into a port
pin, so a typo or a pin of another chip (`D5`, `X3`, `A7`) became a
"valid" pin. Those names are now errors unless the profile defines them.

- If the name is a pin of your MCU that the profile lacks, that is a
  profile gap — please report it. Meanwhile you can add the pin in a custom
  profile (`--profile-dir`).
- If the name is a pin of the MCU's schematic symbol that is not a signal
  you need in firmware (a pad PinmapGen does not recognise), exclude it with
  `--ignore-pin NAME`. Every use is recorded in `pinmap.json`.
- Supply, ground, USB, crystal, reset and debug pins of the built-in
  profiles are recognised and no longer fail. They are listed in
  `pinmap.json` under `connections` with `"kind": "non_gpio"`.

### `ADC0`–`ADC7` on RP2350 — `E205`

These names mean different GPIOs on the RP2350A and RP2350B packages, and
0.5.x silently assumed RP2350B. Name the GPIO (`GP26`, `GP40`, ...).

The RP2350 profile still does not know which package you fitted: it accepts
`GP0`–`GP47`, and `GP30`–`GP47` exist only on RP2350B. Per-package profiles
are planned for 0.7.0. Until then, check that range yourself on an RP2350A
board.

### Malformed rows — `E101`–`E106`

An unbalanced quote, a row with more fields than the header, a missing net
or pin on a row of your MCU, a line break or control character inside a
name. 0.5.x skipped or merged such rows without a message. Fix the row in
the export; the message gives the line number. An EAGLE schematic with a
pin reference that lacks its net, pin or part name gets the equivalent
error (`E106`).

### Arduino header for a pin without a pin number — `E401`

0.5.x wrote `#define NAME 255` for a pin it had no Arduino number for.
`255` compiles and drives nothing, or the wrong thing. 0.6.0 refuses.

- ATSAMD51 has no Arduino pin table in PinmapGen: add `--no-arduino`.
- For a single pin without a number, remove it from the design export or
  skip the Arduino header.

## 3. Outputs that changed

### A net connected to several MCU pins

0.5.x picked one of the pins — which one depended on the order of rows in
the file. 0.6.0 writes one constant per pin, in pin order, and **no**
constant with the bare net name:

```c
#define EN_1 5  // net EN on GP5 (2 pins share this net)
#define EN_2 6  // net EN on GP6 (2 pins share this net)
```

Firmware that used `EN` must choose `EN_1` or `EN_2`. The run reports
warning `W305`, so it stops under `--strict`.

### Header lines in every generated file

Each file now starts with the generator version, a generation id, the
source file name and digest, the profile digest and the MCU reference.
All files of one run carry the same generation id. Nothing in your firmware
needs to change. If you diff generated files in review, expect these lines
to change whenever the netlist changes.

### `pinmap.json`

All existing keys are still present with the same meaning. New keys:
`schema_version`, `connections`, `identifiers`, `diagnostics`, `generation`,
`source`, `profile`, and `metadata.accounting`. The contract is published
as [docs/pinmap.schema.json](../../pinmap.schema.json).

If you validate `pinmap.json` against your own schema with
`additionalProperties: false`, add the new keys.

### New files in the output directory

| Path | What it is |
|------|------------|
| `pinmaps/pinmap.manifest.json` | The list and SHA-256 of the files of the last successful run. Commit it together with the generated files if you commit those. |
| `pinmaps/LAST_RUN_FAILED.txt` | Appears when a run fails and older generated files are still present. It says those files are **not** from the failed run. It is also present while a run is moving files into place, so a run that is killed leaves it behind. It is removed by the next successful run. Do not commit it. |
| `.pinmapgen.lock`, `.pinmapgen-txn/` | Present only while a run is in progress (or after a crash; the next run cleans up). Do not commit them. |
| `pinmapgen-invalid/` | Written only by `--allow-errors`. See below. |

Suggested `.gitignore` lines for a project that commits its pin map:

```
pinmaps/LAST_RUN_FAILED.txt
.pinmapgen.lock
.pinmapgen-txn/
pinmapgen-invalid/
```

### Files of a format you stopped generating

If you generated `pinout.mmd` once and later dropped `--mermaid`, 0.5.x left
the old file in place, looking current. 0.6.0 removes it when PinmapGen
wrote it and nobody edited it (notice `N501`). If the file was edited, or
PinmapGen has no record of writing it, it is left alone and reported
(`W501` — a warning, so it stops a `--strict` run until you delete or move
the file).

PinmapGen never deletes a directory and never touches files other than its
own five output files, the manifest and the failure marker.

## 4. "I need the files anyway"

For debugging, `--allow-errors` writes the files despite errors. It is not
a way back to the old behaviour:

- the files go to `<out-root>/pinmapgen-invalid/`, never over your real
  outputs;
- each is labelled INVALID; the Arduino header contains `#error` and the
  MicroPython module raises on import, so they cannot be built into
  firmware by accident;
- rejected pins are left out — PinmapGen never invents a value;
- the exit code is still 3;
- it cannot be combined with `--strict`, and it does not override fatal
  errors.

PinmapGen does not delete the `pinmapgen-invalid/` folder afterwards, not
even on a later successful run. Delete it yourself when you are done.

## 5. The file watcher

`python -m tools.pinmapgen.watch` now reports a failed regeneration as
`ERROR: VALIDATION FAILED ... outputs were NOT updated` instead of
"generated", and prints the messages. It accepts and forwards `--strict`,
`--allow-numeric-pins`, `--ignore-pin`, `--no-micropython`, `--no-arduino`,
`--no-markdown` and `--diagnostics-file`. It does not accept
`--allow-errors`.

It still does not generate when it starts — only when a file changes.

## 6. The Fusion ULPs

Copy the three `.ulp` files from `fusion_addin/` again, and update the
repository copy the ULP points at **at the same time**. A 0.6.0 ULP with an
older repository shows "Pinmap Generated - Status Unknown"; an older ULP
with a 0.6.0 repository will mis-report failed runs.

What changes for you:

- A run with errors ends in **"Pinmap NOT Generated - Validation Failed"**
  and writes no files. Files already in the folder are from an earlier run.
- A run with warnings or notices ends in **"Pinmap Generated - Review
  Warnings"** with the log.
- `PinmapGen.ulp` has a **Strict** checkbox (warnings block too).

**These ULP changes have not been run inside Fusion Electronics.** They
were reviewed and are covered by checks of the ULP source text only. Before
relying on them, run Test F9 in
[docs/FUSION_TEST_GUIDE.md](../../FUSION_TEST_GUIDE.md) and compare each
dialog with the table there.

## 7. Custom MCU profiles

Existing profile files load unchanged. Three things to know:

- `allow_numeric = true` now only *permits* bare numbers; the user must
  also pass `--allow-numeric-pins`.
- A catch-all pattern in your profile (any letter followed by a number,
  for example) will keep accepting anything that matches it. The built-in profiles no longer have
  one. Consider replacing yours with explicit names.
- New optional tables: `[[non_gpio]]` (supply, ground and similar symbol
  pins, so they are accounted for instead of failing as unknown) and
  `[normalization.rejected]` (names that must not be guessed). See
  [tools/pinmapgen/profiles/README.md](../../../tools/pinmapgen/profiles/README.md).

An invalid profile is now reported as `F009` with the reason, not as an
internal error.

## 8. Python API

- `tools.pinmapgen.normalize` (the `RP2040Profile` shim) is still shipped
  and still deprecated. It will be removed before 1.0.0, no earlier than
  0.8.0. An earlier note naming 0.2.0 was wrong.
- The CLI is the supported interface. The emitter functions
  (`emit_json`, `emit_arduino_header`, ...) can still be called directly,
  but a direct call bypasses the checks, the all-or-nothing publication and
  the manifest that the CLI adds in 0.6.0.

## 9. Quick checklist

1. Run your usual command. Exit code 0 and no messages: you are done.
2. Exit code 3: read each `ERROR` line and its `Hint`. Fix the export, or
   use `--allow-numeric-pins` / `--ignore-pin` / `--no-arduino` where the
   hint says it applies.
3. Update CI: test for exit code 3, not 2; decide whether you want
   `--strict`.
4. If you commit generated files: commit `pinmap.manifest.json` too and add
   the `.gitignore` lines above.
5. Firmware: replace the bare constant of any multi-pin net with the
   indexed one you mean.
6. Fusion users: update ULPs and repository together, then run Test F9.
