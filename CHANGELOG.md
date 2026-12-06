# Changelog

All notable changes to PinmapGen are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions are
`MAJOR.MINOR.PATCH`; while the major version is `0`, a minor release may
change behaviour, and every such change is listed under **Changed** with a
pointer to the migration notes.

## [0.6.0] - Unreleased

**Data integrity and reliability.** PinmapGen now either writes a pin map
that faithfully represents the schematic export, or fails visibly and
writes nothing. This release changes exit codes and refuses several inputs
that earlier versions accepted and silently misread — read the
[migration guide](docs/releases/0.6.0/MIGRATION_GUIDE.md) before upgrading
a CI job or a script.

### Changed (may require action)

- **Errors block the run by default.** A pin map with errors is no longer
  written with exit code 0. The run stops with exit code **3** and writes
  nothing. `--strict` now additionally blocks on warnings.
- **Exit codes.** `0` generated, `1` fatal (input / profile / output
  directory), `2` command-line usage only, `3` validation failed.
  Validation failures used to be `2` (and only under `--strict`); an
  unknown `--mcu` used to be `2` and is now `1`.
- **Bare numbers in the pin column are refused** (`E202`) instead of being
  read as GPIO numbers. A number in a netlist is usually a package pad, and
  pad 4 is not GPIO 4. Pass `--allow-numeric-pins` if the column really
  holds logical GPIO numbers.
- **Pin names are no longer "repaired".** Seven profiles had a catch-all
  rule that turned any letter-plus-number (`D5`, `X3`, `A7`) into a port
  pin. Such names are now errors (`E201`) unless the profile defines them.
- **A net on several MCU pins** now yields one indexed constant per pin
  (`EN_1`, `EN_2`, in pin order) and no constant named after the net
  alone. Previously one pin was picked depending on row order.
- **RP2350:** `ADC0`–`ADC7` are refused as pin names (`E205`): they are
  different pins on RP2350A and RP2350B, and the profile used to assume
  RP2350B silently. Name the GPIO.
- **Arduino output for a pin without a pin number is an error** (`E401`),
  not `#define NAME 255`. ATSAMD51 has no pin table: use `--no-arduino`.
- Malformed CSV records (unbalanced quote, too many fields, missing net or
  pin for the selected MCU, line break inside a name) are errors
  (`E101`–`E104`) instead of being skipped or merged. The same applies
  to an EAGLE pin reference that lacks its net, pin or part name (`E106`),
  and to a net or pin name containing a control character (`E105`).
- An output file of a format that is no longer selected (for example
  `pinout.mmd` after dropping `--mermaid`) is removed when PinmapGen wrote
  it and it is unmodified (`N501`); otherwise it is reported (`W501`).
- Console messages have a new, uniform form:
  `ERROR [E201] line 8: ... Hint: ...`. Scripts that matched the old
  message text should use the exit code, the `PINMAPGEN-STATUS:` line or
  `--diagnostics-file` instead.

### Added

- **Typed diagnostics** with stable codes and five severities (FATAL,
  ERROR, WARNING, NOTICE, INFO), one collection per run from which the
  console output, the exit code, `pinmap.json`, the log and the report
  file are all derived. Reference: `docs/diagnostics.md`.
- `--allow-errors` (debugging aid: writes INVALID-labelled files into
  `<out-root>/pinmapgen-invalid/`, exit code still 3),
  `--allow-numeric-pins`, `--ignore-pin NAME`, `--diagnostics-file PATH`.
- A machine-readable last line on stdout:
  `PINMAPGEN-STATUS: result=... exit=... errors=... outputs=...`.
- **Transactional output.** All files of a run are staged, verified and
  published together; any failure restores the previous files. A manifest
  (`pinmaps/pinmap.manifest.json`) records the set. A failed run leaves
  existing files untouched and marks them with
  `pinmaps/LAST_RUN_FAILED.txt`. Concurrent runs into one directory are
  refused. A run that is killed while moving files leaves that marker
  behind (it is written before the first file moves), and the next run
  restores the last complete set before doing anything else. If a
  restore cannot be completed the status line says `outputs=inconsistent`
  (`F014`).
- `--log-file` and `--diagnostics-file` may not name a file PinmapGen
  generates or uses for bookkeeping; such a path is a usage error (exit
  code 2). Earlier a log could silently replace a generated file.
- **`pinmap.json` contract**: `schema_version` (`1.0`), `connections` (a
  ledger accounting for every connection of the MCU), `identifiers`,
  `diagnostics`, `generation`, `source` (file SHA-256 and an
  order-independent connectivity digest) and `profile` (digest). Schema:
  `docs/pinmap.schema.json`.
- **Provenance header** (generator version, generation id, source name and
  digest, profile digest, MCU reference) in every generated file.
- **Non-GPIO pins.** Supply, ground, USB, crystal, reset, debug and
  similar pins of the MCU symbol are recognised per profile
  (`[[non_gpio]]`) and accounted for instead of failing as unknown pins.
- A separate `Pad` / `Pin Number` CSV column is read and recorded; it is
  never used to choose a GPIO. A file with only a pad column is refused.
- CSV: an Excel `sep=` first line is honoured; UTF-16 is accepted when it
  has a byte-order mark; undecodable input is refused with an explanation.
- EAGLE: hierarchical designs are detected (`F007` when the MCU is inside
  a module, `N601` otherwise).
- Watcher: reports validation failures and fatal errors as such, and
  forwards `--strict`, `--allow-numeric-pins`, `--ignore-pin`, the
  `--no-*` format options and `--diagnostics-file`.
- Fusion ULPs: result dialogs are decided by the exit code and status
  line; a *Strict* checkbox in `PinmapGen.ulp`. **Not yet run inside
  Fusion** — see `docs/FUSION_TEST_GUIDE.md`, Test F9.
- `CHANGELOG.md`, `SECURITY.md`, `MANIFEST.in`.

### Fixed

- A quoted CSV field with an unbalanced quote could swallow following rows
  without any message (PMG-001).
- Connections to pins the profile did not know were dropped while the run
  still reported success (PMG-008, PMG-009).
- The same connection given twice (`GP5` and `GPIO5`) was reported as a
  net on two pins (PMG-035).
- Output depended on the order of rows for multi-pin nets (PMG-007).
- A failure while writing could leave a mix of new and old files; files of
  a deselected format stayed behind looking current (PMG-011, PMG-012).
- `--verbose` crashed with `UnicodeEncodeError` on consoles using cp437,
  cp850, cp932, cp936, cp949 or ASCII (PMG-025).
- EAGLE files declaring XML entities were expanded (PMG-039); they are now
  refused before expansion.
- An invalid custom profile was reported as an internal error.
- Text from the schematic or command line (net names, the source file
  name, the MCU reference) could terminate the comment or docstring it was
  printed in inside generated code.
- The source distribution lacked the fixtures its tests need (PMG-036).
- The release workflow interpolated the dispatch input and commit subjects
  into shell scripts (PMG-029).
- Documentation that contradicted the code: version and test count in the
  README, output format reference, removal version of the `normalize.py`
  shim (PMG-030, PMG-046).

### Deprecated

- `tools.pinmapgen.normalize` (the `RP2040Profile` shim) remains
  deprecated. It still ships in 0.6.0 and will be removed before 1.0.0,
  no earlier than 0.8.0.

### Known limitations

- The ULP changes are not verified inside Fusion Electronics.
- One RP2350 profile serves both packages and does not check which one is
  fitted; per-package profiles are planned for 0.7.0.
- The non-GPIO pin lists of the STM32G0, ATmega328P and ATmega2560
  profiles, and the Raspberry Pi Pico board-power names, were not checked
  against a vendor symbol or datasheet.
- The watcher still does not generate on start.

## [0.5.2] - 2026-08-31

First internally consistent corrective release: the tag, `pyproject.toml`,
`--version` and the version stamped into generated files agree. See the
GitHub release notes for v0.5.2.

## [0.5.1] - 2025-09-27

Tag only — no GitHub release was published for it. The tag is left in
place (published tags are never moved or deleted); it fixed the release
workflow and contains no functional change over 0.5.0.

## [0.5.0] - 2025-09-27

Multi-MCU support release. See the GitHub release notes for v0.5.0.
