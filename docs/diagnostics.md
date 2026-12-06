# Diagnostics, exit codes and failure behaviour

*Applies to PinmapGen 0.6.0 and later.*

PinmapGen either writes a pin map that faithfully represents the schematic
export, or it fails visibly and writes nothing. This page is the reference
for how it tells you which of the two happened.

## Exit codes

| Code | Meaning | Output files |
|------|---------|--------------|
| `0` | The pin map was generated (possibly with warnings or notices — read them). | Written, as one complete set |
| `1` | Fatal error: the input, the MCU profile or the output directory could not be used. | None written; existing files untouched |
| `2` | The command line was wrong (unknown option, missing argument). | None written |
| `3` | Validation failed: the pin map has errors, or it has warnings and `--strict` was given. | None written (see `--allow-errors` below) |

> **Changed in 0.6.0.** Validation failures used to exit with `2` and only
> under `--strict`. They now exit with `3`, and errors block the run with
> or without `--strict`. See the
> [migration guide](releases/0.6.0/MIGRATION_GUIDE.md).

## Severities

| Severity | Blocks the run | Meaning |
|----------|----------------|---------|
| `FATAL` | Always (exit `1`) | The run could not be carried out at all. |
| `ERROR` | Always (exit `3`) | Some part of the input could not be turned into a trustworthy pin map. |
| `WARNING` | Only with `--strict` (exit `3`) | The pin map was generated, but something about it deserves a human decision. |
| `NOTICE` | Never | PinmapGen made an interpretation you asked for or should know about. |
| `INFO` | Never | Bookkeeping; shown with `--verbose` and recorded in `pinmap.json`. |

`FATAL`, `ERROR`, `WARNING` and `NOTICE` messages are printed to standard
error in the form

```
ERROR [E201] line 8: Pin 'ZZ9' on net 'BAD' is not a known RP2040 pin name; the connection was not mapped. Hint: ...
```

At most ten messages per code are printed; a trailer says how many were
left out. `--verbose` and `--diagnostics-file` show all of them.

## Options that change failure behaviour

| Option | Effect |
|--------|--------|
| `--strict` | Warnings block too. Recommended for CI. |
| `--allow-errors` | Debugging aid. When the pin map has errors, the files are still written — into `<out-root>/pinmapgen-invalid/`, never next to valid outputs — and every one is labelled INVALID (the Arduino header starts with `#error`, the MicroPython module raises on import). The exit code is still `3`. It never overrides a fatal error, never invents a pin for a rejected connection, and cannot be combined with `--strict`. |
| `--allow-numeric-pins` | Accept a bare number in the pin column as a logical GPIO number (`4` → `GP4`). Off by default: a bare number in a netlist is usually a package pad number, and pad 4 is not GPIO 4. Each accepted number is reported (`N201`). |
| `--ignore-pin NAME` | Leave this MCU symbol pin out of the pin map (repeatable). For a pin PinmapGen does not recognise and that firmware does not need. Each use is reported (`N203`) and recorded in `pinmap.json`. |
| `--diagnostics-file PATH` | Write a JSON report of the run — on success and on failure. |

## The status line

The last line on standard output of every run is machine-readable. Front
ends (the Fusion ULP, the file watcher, your own scripts) should use it and
the exit code instead of matching message text:

```
PINMAPGEN-STATUS: result=ok-with-warnings exit=0 fatal=0 errors=0 warnings=1 notices=0 outputs=published
```

| Field | Values |
|-------|--------|
| `result` | `ok`, `ok-with-warnings`, `validation-failed`, `fatal`, `usage-error` |
| `exit` | the process exit code |
| `fatal`, `errors`, `warnings`, `notices` | counts for this run |
| `outputs` | `published` (a new complete set was written), `unchanged` (nothing was written), `invalid-artifacts` (`--allow-errors` wrote to `pinmapgen-invalid/`), `inconsistent` (`F014` only: publishing was interrupted and could not be undone — do not use the files until a run succeeds) |

## The diagnostics file

`--diagnostics-file run.json` writes:

```json
{
  "schema": "pinmapgen-diagnostics/1",
  "generator": {"name": "PinmapGen", "version": "0.6.0"},
  "result": "validation-failed",
  "exit_code": 3,
  "strict": false,
  "allow_errors": false,
  "counts": {"fatal": 0, "error": 1, "warning": 0, "notice": 0, "info": 0},
  "outputs": {"state": "unchanged", "files": [], "removed": []},
  "diagnostics": [
    {
      "code": "E201", "name": "pin-unknown", "severity": "ERROR",
      "stage": "normalize", "message": "...", "hint": "...",
      "source_file": "netlist.csv", "line": 8,
      "mcu": "rp2040", "mcu_ref": "U1", "net": "BAD", "raw_pin": "ZZ9"
    }
  ]
}
```

The console, the status line, the diagnostics file and the `diagnostics`
array of `pinmap.json` are all views of one list collected during the run;
they cannot disagree. (`pinmap.json` leaves out diagnostics about the
output directory — codes `x5xx` and `F011`–`F014` — so that identical input
always produces identical files.)

## How output is written

1. All files of a run are first written to a private staging directory
   (`<out-root>/.pinmapgen-txn/`) and checked.
2. Only then are they moved into place, with `pinmaps/pinmap.manifest.json`
   last. If any step fails, every file is put back as it was.
3. The manifest lists each file of the run with its SHA-256 and the run's
   *generation id*. Every generated file carries the same id in its header,
   so a set can be checked for consistency by eye or by script.

Consequences:

- **A failed run never changes the existing output files.** Because files
  from an earlier run could be mistaken for the result of the failed one,
  PinmapGen says so on the console and writes
  `pinmaps/LAST_RUN_FAILED.txt` next to them. The next successful run
  removes that file.
- **Files of a format you stopped generating are not left behind.** If an
  earlier run wrote `pinout.mmd` and this run omits `--mermaid`, the file
  is removed (`N501`) — provided the manifest shows PinmapGen wrote it and
  it has not been edited since. Otherwise it is left alone and reported
  (`W501`).
- **Nothing else in the output directory is touched.** PinmapGen only ever
  writes or removes its own five output files, the manifest, the failure
  marker and its working directory.
- Two runs into the same directory at once are refused (`F013`).
- If a run is killed while moving files into place (power loss, a closed
  terminal), it cannot report anything — so `pinmaps/LAST_RUN_FAILED.txt`
  is already on disk during that step, saying that the files may be a mix
  of two runs. The next run, whether or not it succeeds itself, first
  restores the last complete set (`N502`). If it cannot, it stops with
  `F014` and the status line says `outputs=inconsistent`.

## Diagnostic codes

The letter is the severity. For `E`, `W`, `N` and `I` codes the first digit
is the area: `1` reading the input, `2` pin names, `3` the pin map,
`4` output formats, `5` the output directory, `6` schematic structure.

### Fatal (exit 1)

| Code | Name | Meaning |
|------|------|---------|
| `F001` | `input-not-found` | The input file does not exist. |
| `F002` | `input-unreadable` | The input cannot be read or is not UTF-8 (UTF-16 is accepted only with a byte-order mark). |
| `F003` | `input-format` | The file is not a netlist CSV / EAGLE schematic PinmapGen can parse (for example, no header row, or required columns missing). |
| `F004` | `header-ambiguous` | Two columns of the CSV map to the same field. |
| `F005` | `pad-only-input` | The CSV has a pad-number column but no pin-name column. Pad numbers cannot be turned into GPIO numbers. |
| `F006` | `unsafe-xml` | The schematic declares XML entities; refused without expanding them. |
| `F007` | `hierarchical-design-unsupported` | The MCU is inside a hierarchical module, which PinmapGen cannot flatten. |
| `F008` | `unknown-profile` | No MCU profile of that name. |
| `F009` | `profile-invalid` | The MCU profile failed validation. |
| `F010` | `mcu-ref-not-found` | No row/part with the given reference designator. |
| `F011` | `output-not-writable` | The output directory or one of the output files cannot be written (read-only, a directory in the way, ...). Checked before anything is replaced. |
| `F012` | `output-transaction-failed` | Writing or checking the staged files failed, or publication failed and every file was restored. |
| `F013` | `output-locked` | Another PinmapGen run is writing to the same directory. |
| `F014` | `output-rollback-failed` | Publication failed **and** the previous files could not all be restored: the output directory may hold a mix of two runs. Run PinmapGen again; it completes the restore first. |
| `F099` | `internal-error` | A defect in PinmapGen, or the run was cancelled. |

### Errors (exit 3)

| Code | Name | Meaning |
|------|------|---------|
| `E101` | `csv-malformed-quoting` | Unbalanced or misplaced double quote; rows may have been swallowed. |
| `E102` | `csv-record-too-long` | A row has more fields than the header. |
| `E103` | `csv-missing-field` | A row of the selected MCU lacks its net or pin. |
| `E104` | `csv-field-linebreak` | A net, pin or reference field spans lines. |
| `E105` | `name-control-character` | A net or pin name contains a control character. |
| `E106` | `schematic-incomplete-pin-reference` | A pin reference in an EAGLE schematic lacks its net, pin or part name (a damaged or hand-edited file). |
| `E201` | `pin-unknown` | The pin name is not a pin of this MCU. |
| `E202` | `pin-numeric-ambiguous` | The pin is a bare number (see `--allow-numeric-pins`). |
| `E203` | `pin-numeric-unsupported` | A bare number on an MCU whose pins are not numbered (ports such as `PA5`). |
| `E204` | `pin-decorated-ambiguous` | A compound pin name that names more than one pin. |
| `E205` | `pin-name-rejected` | A name the profile declares ambiguous (for example `ADC0` on RP2350, which is a different pin on each package). |
| `E301` | `pin-conflict` | One MCU pin is connected to more than one net. |
| `E302` | `no-signal-pins` | None of the connections is a GPIO. |
| `E401` | `output-unrepresentable` | A pin has no value in a selected output format (for example no Arduino pin number). Deselect the format or move the signal. |

### Warnings (exit 0; exit 3 with `--strict`)

| Code | Name | Meaning |
|------|------|---------|
| `W301` | `pin-advisory` | The profile has a caution for this pin (boot strapping, input-only, ...). |
| `W302` | `capability-mismatch` | The net name suggests a function the pin does not have. |
| `W303` | `rail-on-gpio` | A net named like a power rail is on a GPIO. |
| `W304` | `output-role-on-input-only-pin` | An output-style net is on an input-only pin. |
| `W305` | `multi-pin-net` | One net is on several MCU pins. The firmware files define one indexed constant per pin (`NET_1`, `NET_2`, in pin order) and no constant named after the net alone. |
| `W306` | `lonely-differential-half` | Only one half of a differential pair was found. |
| `W401` | `arduino-numbering-core-specific` | The Arduino pin numbers are only right for some cores. |
| `W402` | `micropython-port-missing` | MicroPython does not run on this MCU. |
| `W501` | `stale-artifact-not-owned` | An output file of a format not selected in this run exists and was not removed (edited, or not written by PinmapGen). |

### Notices and information (never block)

| Code | Name | Meaning |
|------|------|---------|
| `N101` | `csv-dialect` | The CSV used a non-default dialect (delimiter, `sep=` line, UTF-16 with BOM). |
| `N102` | `csv-row-other-part-skipped` | Malformed rows that belong to other parts were skipped. |
| `N201` | `numeric-pin-accepted` | A bare number was taken as a GPIO number (`--allow-numeric-pins`). |
| `N202` | `decorated-pin-name` | A compound pin name such as `GPIO5/SDA` was reduced to its pin. |
| `N203` | `pin-ignored-by-user` | A pin was left out because of `--ignore-pin`. |
| `N301` | `identifier-renamed` | A constant was renamed (reserved word or collision). |
| `N501` | `stale-artifact-removed` | An output file from an earlier run was removed. |
| `N502` | `interrupted-run-recovered` | An interrupted run was rolled back. |
| `N503` | `stale-lock-removed` | An abandoned lock file was removed. |
| `N504` | `cleanup-incomplete` | The working directory could not be removed. |
| `N601` | `hierarchical-top-level-only` | The schematic has modules; only the top level was read. |
| `I101` | `unconnected-pin-row` | A row with no net (unconnected pin). |
| `I201` | `non-gpio-connections` | Connections to recognised non-GPIO pins (supply, ground, USB, ...) were accounted for and left out of the pin map. |
| `I202` | `duplicate-connection` | The same connection was stated twice; counted once. |

Codes are stable identifiers: a code is never reused for a different
meaning. New codes may be added in any release.
