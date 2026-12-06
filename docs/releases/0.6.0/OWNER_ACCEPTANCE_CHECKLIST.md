# PinmapGen 0.6.0 — Owner Acceptance Checklist

This is the hands-on check that only the owner can do: real Fusion
schematics, the ULP dialogs, and a judgement on whether the messages make
sense. Automated verification is reported separately in
[VERIFICATION_REPORT.md](VERIFICATION_REPORT.md) and is not repeated here.

Plan for about 60–90 minutes. You need the branch
`sprint/0.6.0-data-integrity` checked out, Python 3.11+, and Fusion
Electronics with one real schematic that has an MCU on it.

For each step, record **Pass / Fail** and keep the evidence named in the
last column (a folder of screenshots and logs is enough). Anything that
fails or surprises you is worth an issue, even if the tool "technically"
did what this page says.

Run commands from the repository root. `OUT` is any empty scratch folder,
for example `C:\temp\pmg-accept`.

## A. Bundled example (5 min)

| # | Do | Expect | Evidence |
|---|----|--------|----------|
| A1 | `python -m tools.pinmapgen.cli --version` | `0.6.0` | — |
| A2 | `python -m tools.pinmapgen.cli --csv examples/simple_led/netlist.csv --mcu rp2040 --mcu-ref U1 --out-root OUT --mermaid --strict` | "Pinmap files generated successfully"; last line `PINMAPGEN-STATUS: result=ok exit=0 ... outputs=published`; six files under `OUT` (five outputs + `pinmaps/pinmap.manifest.json`) | Console text |
| A3 | Open `OUT/firmware/include/pinmap_arduino.h` and `OUT/pinmaps/pinmap.json` | Header lines name the generator `0.6.0`, the source `netlist.csv` and a generation id; the **same** id is in both files. Pin numbers match `examples/simple_led/netlist.csv` | — |
| A4 | Run A2 again | Exit 0; no errors | — |

## B. A real Fusion schematic through the CLI (20 min)

This is the most valuable step: the automated tests use synthetic netlists
only. Use a schematic whose MCU symbol has its supply and ground pins
connected.

| # | Do | Expect | Evidence |
|---|----|--------|----------|
| B1 | In Fusion, run `export_netlist.ulp`; note where the CSV is written | "Netlist exported." | **Keep the CSV** (see section G) |
| B2 | Open the CSV. Look at the header row and the MCU's rows | A pin-**name** column (`GP5`, `GPIO21`, `PA5`, `VDD` ...). If there is also a pad-number column it is a separate column | Screenshot of the first MCU rows |
| B3 | Run the CLI on that CSV with your MCU and reference, `--out-root OUT2` | One of: (a) exit 0; (b) exit 3 with `ERROR` lines that each name a net, a pin and a line number | Full console text |
| B4 | **Logical pin vs pad.** For five signals you know, compare the pin in `OUT2/firmware/docs/PINOUT.md` with the schematic | Each is the GPIO you wired — not the pad number | Note of the five signals |
| B5 | **Supply and ground.** Open `OUT2/pinmaps/pinmap.json`, search for `"non_gpio"` | The MCU's supply, ground, crystal, USB, reset and debug pins appear in `connections` with `"kind": "non_gpio"` and a category. None of them is in `pins` | — |
| B6 | **Nothing lost.** In `pinmap.json`, read `metadata.accounting` | `connections` equals the number of MCU rows in the CSV that have a net (rows for unconnected pins are not counted), and equals `gpio + non_gpio + duplicate + ignored + rejected` | The `accounting` block |
| B7 | If B3 gave errors: are they *right*? For each `E201` (unknown pin), decide: typo in the schematic, a symbol pin PinmapGen should recognise, or a pin of another chip | You can explain every error. A pin of your MCU that PinmapGen does not know is a profile gap — file it with the symbol's pin name | The list, with your verdict per pin |

If your MCU's symbol exports **only numbers** in the pin column, you will
get `E202` for every pin. That is intended. Do not reach for
`--allow-numeric-pins` unless you have confirmed those numbers are GPIO
numbers and not pads — and please report which library symbol it was.

## C. Diagnostics you can act on (10 min)

Make a copy of the CSV from B1 and break it three ways, one at a time.

| # | Change | Expect | Evidence |
|---|--------|--------|----------|
| C1 | Change one MCU pin name to `ZZ9` | Exit 3; `ERROR [E201] line N: Pin 'ZZ9' on net '...'` with a hint; "No output files were written" (or "left unchanged" if `OUT` had files) | Console text |
| C2 | Put two different nets on one MCU pin | Exit 3; `ERROR [E301]` naming the pin and both nets | Console text |
| C3 | Put one net on two MCU pins | Exit 0 with `WARNING [W305]`; the header has `NET_1` and `NET_2` and **no** plain `NET` | The `#define` lines |
| C4 | Repeat C3 with `--strict` | Exit 3, nothing written | — |
| C5 | Add `--diagnostics-file OUT/run.json` to C1 | `run.json` exists and lists the same error with `"code": "E201"` | The file |

Question to answer for yourself: **would a student understand each message
without help?** Note any that would not.

## D. A failed run must not damage good output (10 min)

| # | Do | Expect | Evidence |
|---|----|--------|----------|
| D1 | Generate from the good CSV into `OUT3`. Note the generation id in `pinmap.json` | Exit 0 | The id |
| D2 | Generate from the C1 (broken) CSV into the same `OUT3` | Exit 3. All five files are byte-for-byte as after D1 (same generation id). A new file `OUT3/pinmaps/LAST_RUN_FAILED.txt` says the files are from an earlier run | Marker file text |
| D3 | Open `OUT3/firmware/docs/PINOUT.md` in Word or Excel (so Windows locks it), then generate from the **good** CSV | Exit 1 with `FATAL [F011]` or `[F012]`; every file still as after D1; no half-written files; no `.pinmapgen-txn` folder left behind | Console text, folder listing |
| D4 | Close the file and generate again | Exit 0; `LAST_RUN_FAILED.txt` is gone | — |
| D5 | Put a file of your own, `OUT3/firmware/my_notes.txt`, and regenerate | Your file is untouched | — |

## E. Regeneration and selected formats (10 min)

| # | Do | Expect | Evidence |
|---|----|--------|----------|
| E1 | Generate twice with `--reproducible` into two folders; compare them (`fc /b` or a diff tool) | All files identical, including the manifest | — |
| E2 | Generate with `--mermaid`, then again **without** it, same folder | Second run reports `NOTICE [N501]` and `firmware/docs/pinout.mmd` is removed | Console text |
| E3 | Generate with `--mermaid`, edit `pinout.mmd` by hand, generate without `--mermaid` | `WARNING [W501]`; your edited file is still there | Console text |
| E4 | Generate with `--no-arduino --no-markdown` into an empty folder | Only `pinmap.json`, the manifest and the MicroPython module exist | Folder listing |
| E5 | `--allow-errors` with the C1 CSV into `OUT3` | Exit 3. Files appear only under `OUT3/pinmapgen-invalid/`; the header there contains an `#error` line; the good files in `OUT3` are unchanged | Folder listing |

## F. The Fusion ULPs (20 min) — never yet run in Fusion

The ULP changes in this release were reviewed and are checked as source
text, but **nobody has executed them inside Fusion Electronics**. This
section is the first real test. Follow
[docs/FUSION_TEST_GUIDE.md](../../FUSION_TEST_GUIDE.md), **Test F9**
(cases F9a–F9j), after copying the three `.ulp` files from `fusion_addin/`
into your ULP folder.

Record the Fusion version, and for every case the dialog **title** and
whether files appeared. The four that matter most:

| Case | The ULP must say | And must not |
|------|------------------|--------------|
| F9a clean design | "Pinmap Generation Complete!" | — |
| F9b net on two pins | "Pinmap Generated - Review Warnings" with the log | show the plain success dialog |
| F9d one pin on two nets | "Pinmap NOT Generated - Validation Failed" | say success, or open the output folder |
| F9e wrong reference | "Pinmap NOT Generated - Fatal Error" | say success |

If any dialog fails to appear, the ULP stops with a script error, or a
title does not match: that is a release blocker for the ULP. Capture the
exact error text — a ULP syntax error will name a line number.

Also do one end-to-end run of `PinmapGen.ulp` on your real schematic and
repeat checks B4 and B5 on its output.

## G. Fixtures worth keeping

The test suite has **no real Fusion export**. Each of these, once you are
happy that PinmapGen handles it correctly, would become a permanent
regression fixture. Remove anything confidential first (net names can be
changed; the pin names and structure are what matter).

1. **The CSV from B1** — a full MCU symbol with supply and ground pins, as
   written by `export_netlist.ulp`. Highest value: it pins down the real
   column names and pin-name spelling of your library.
2. **The same design's `.sch` file** — to check the EAGLE parser against
   the CSV export of the same design (the `pins` section of the two
   `pinmap.json` files should be identical).
3. **A netlist from a symbol whose pin column has pad numbers** (if you
   have a library part like that) — the case `E202` exists for.
4. **One export per MCU family you teach with** (ESP32, STM32, AVR) — the
   non-GPIO pin lists for STM32G0, ATmega328P and ATmega2560 were written
   from memory of the datasheets and have not been checked against a real
   symbol.
5. **A hierarchical design** (with a module), if you use them.

For each, keep: the export file, the exact command, the console output and
the generated `pinmap.json`.

## H. Sign-off

| Question | Answer |
|----------|--------|
| Sections A–E pass on the CLI? | |
| Test F9 passes in Fusion (version: ____)? | |
| Any error message you could not act on? | |
| Any pin of a real symbol reported as unknown (`E201`)? | |
| Real exports saved for fixtures (which)? | |
| Accept 0.6.0 as a release candidate? | |

Until section F has been run, the honest status of the ULPs is
"changed, reviewed, untested in Fusion".
