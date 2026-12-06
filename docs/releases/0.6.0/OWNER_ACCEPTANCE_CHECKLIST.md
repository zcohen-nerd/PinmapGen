# PinmapGen 0.6.0 — Owner Acceptance Checklist

These are the tests that only the owner can run: inside Fusion
Electronics, on a real schematic, and on a real board. Nothing on this
page has been done by anyone yet. The automated verification is reported
separately in [VERIFICATION_REPORT.md](VERIFICATION_REPORT.md) and is not
repeated here.

This is the acceptance test for 0.6.0 only. It is not the full
qualification that a 1.0 release will need.

## Before you start

You need:

- Windows, with Fusion (Electronics workspace) and Python 3.11 or newer.
- This branch checked out: `sprint/0.6.0-data-integrity`.
- One real schematic of yours with a supported MCU on it, with the MCU's
  supply and ground pins connected.
- For section D: the board that schematic describes (or a development
  board wired the same way), and a way to load firmware onto it.

Plan for about two hours with one board. Sections A to C and E need no
hardware.

**How to record.** Each test has a result field. Write one of:

- **Pass** — you saw exactly what "Expected" says.
- **Fail** — you saw something else. Keep the evidence and write what
  you saw, even if the tool "technically worked".
- **Blocked** — the test could not be run (say why: an earlier test
  failed, no such board, not applicable to your MCU).

Keep the evidence in one folder: screenshots, console text, the files
named in each test. Record once, at the top of your notes: the Fusion
version (Help menu, About), the Windows version, the Python version
(`python --version`), and the commit you tested
(`git log -1 --format=%H`).

**Commands** are run from the repository root in PowerShell. `OUT` stands
for an empty scratch folder of your choice, for example
`C:\temp\pmg-accept`. Use a new sub-folder where a test says so.

**If section A fails at A2**, the ULPs do not load. That is a release
blocker. Record the error text and go on with sections B to E using a
netlist you export another way, or stop there.

---

## A. Fusion installation and launch

The ULP scripts were changed in 0.6.0 and have **never been run inside
Fusion**. They were written without a ULP compiler, so a syntax error is
possible. This section finds out.

### A1. Install the three scripts

- **Procedure:** Close Fusion. Copy `fusion_addin\PinmapGen.ulp`,
  `fusion_addin\PinmapGen_Manual.ulp` and `fusion_addin\export_netlist.ulp`
  to `%APPDATA%\Autodesk\Autodesk Fusion 360\API\ULPs\`. Start Fusion.
- **Expected:** The three files are in that folder. Fusion starts
  normally.
- **Evidence:** A listing of the folder; the Fusion version.
- **Result:** Pass / Fail / Blocked — ______

### A2. Launch `PinmapGen.ulp`

- **Procedure:** Open your schematic in the Electronics workspace.
  *Automation → Run ULP*, choose **PinmapGen**.
- **Expected:** A dialog opens with these fields: PinmapGen repository,
  MCU reference designator, project name, MCU type (with buttons for the
  13 profiles), output directory, the output format boxes, and a box
  **Strict: treat warnings as errors (nothing is written)**. No error
  message appears, in a pop-up or in the Text Commands panel.
- **Evidence:** A screenshot of the dialog. If there is an error: its
  exact text, including any line number.
- **Result:** Pass / Fail / Blocked — ______

### A3. Launch `export_netlist.ulp`

- **Procedure:** *Automation → Run ULP*, choose **export_netlist**. Pick
  a place to save. Do this even if A2 failed.
- **Expected:** A message "Netlist exported." and a CSV file at the place
  you chose.
- **Evidence:** The CSV file. **Keep it**: section B uses it.
- **Result:** Pass / Fail / Blocked — ______

### A4. Launch `PinmapGen_Manual.ulp`

- **Procedure:** *Automation → Run ULP*, choose **PinmapGen_Manual**.
  Look at the dialog, then cancel.
- **Expected:** A dialog with the same fields as in A2. No error.
- **Evidence:** A screenshot.
- **Result:** Pass / Fail / Blocked — ______

---

## B. Real schematic generation

Every input the automated tests use was written by hand. This section is
the first time PinmapGen 0.6.0 meets a file that Fusion wrote.

### B1. Look at the exported CSV

- **Procedure:** Open the CSV from A3 in a text editor (not Excel). Find
  the rows of your MCU.
- **Expected:** The first line is
  `"RefDes","Pin","Component","Net","Pad"`. In your MCU's rows, the `Pin`
  column holds pin **names** (`GP5`, `GPIO21`, `PA5`, `VDD` and so on),
  not bare numbers. The `Pad` column holds the package pad. The
  `Component` column holds the same text in every row of the MCU.
- **Evidence:** The first ten rows of your MCU. **Write down the
  `Component` text exactly**; B4 depends on it.
- **Result:** Pass / Fail / Blocked — ______

If the `Pin` column holds only numbers, every pin will be refused in B2
(`E202`). That is intended. Do not use `--allow-numeric-pins` unless you
have confirmed that the numbers are GPIO numbers and not pads, and note
which library symbol it was.

### B2. Run the CLI on it

- **Procedure:**
  `python -m tools.pinmapgen.cli --csv <your.csv> --mcu <profile> --mcu-ref <ref> --out-root OUT\b2 --mermaid`
  with your MCU's profile name (`python -m tools.pinmapgen.cli --list-mcus`
  lists them) and its reference designator.
- **Expected:** One of two outcomes. (a) The last line is
  `PINMAPGEN-STATUS: result=ok ...` or `result=ok-with-warnings ...`,
  and six files exist under `OUT\b2`. (b) The last line says
  `result=validation-failed exit=3`, nothing was written, and every
  `ERROR` line names a net, a pin and a line number of the CSV.
- **Evidence:** The complete console text. For (b), go to B6 before the
  other tests.
- **Result:** Pass / Fail / Blocked — ______

### B3. Logical pins, not pads

- **Procedure:** Open `OUT\b2\firmware\docs\PINOUT.md`. Choose five
  signals you know well, on different parts of the chip. Compare the pin
  shown for each with the schematic.
- **Expected:** Each is the GPIO you wired, by name. None is the pad
  number.
- **Evidence:** The five signals with the pin from the schematic and the
  pin from `PINOUT.md`.
- **Result:** Pass / Fail / Blocked — ______

### B4. Is the profile check told the truth?

- **Procedure:** Open `OUT\b2\pinmaps\pinmap.json` and find
  `"mcu_identity"`.
- **Expected:** `evidence` quotes the `Component` text you wrote down in
  B1. `status` is `"matched"` if that text contains the chip's part
  number (for example `RP2040`, `ESP32-WROOM-32E`, `STM32G071RBT6`,
  `ATMEGA328P-AU`). It is `"not-established"`, and the console showed
  `NOTICE [N302]`, if the text does not contain a part number (a module
  called `PICO`, a generic name). It must not be `"mismatch"` or
  `"uncertain"` when you chose the right profile.
- **Evidence:** The `mcu_identity` block.
- **Result:** Pass / Fail / Blocked — ______

A real part that is reported as `mismatch` with the correct profile is a
defect in PinmapGen. Report the `Component` text.

### B5. The wrong profile is caught

- **Procedure:** Only if B4 showed `"matched"`. Run B2 again with a
  profile of another manufacturer (for an RP2040, use `--mcu esp32`) and
  `--out-root OUT\b5`.
- **Expected:** Exit code 3 (`$LASTEXITCODE` in PowerShell). An
  `ERROR [E303]` line that quotes your `Component` text and names both
  devices. `OUT\b5` contains no `pinmaps` and no `firmware` folder.
- **Evidence:** The console text.
- **Result:** Pass / Fail / Blocked — ______ (Blocked if B4 was
  `not-established`)

### B6. Every refusal is right

- **Procedure:** Only if B2 ended with errors. For each `ERROR` line,
  decide which it is: a mistake in the schematic; a pin of your MCU that
  PinmapGen should know (a gap in the profile); a board label such as
  `D13` (refused on purpose); or a pin that is not an MCU signal at all
  (a shield or mounting pin).
- **Expected:** You can explain every error. For a pin that is not an
  MCU signal, running again with `--ignore-pin <NAME>` removes that
  error, and the console shows a line "Left out at your request
  (--ignore-pin): ...". For a profile gap there is no workaround:
  report the pin name.
- **Evidence:** The list of errors with your verdict for each.
- **Result:** Pass / Fail / Blocked — ______

### B7. Supply and ground pins are accounted for

- **Procedure:** In `pinmap.json`, search for `"non_gpio"`. Then read
  `metadata.accounting`.
- **Expected:** The supply, ground, crystal, reset, debug and USB pins of
  the MCU appear in `connections` with `"kind": "non_gpio"`. None of them
  is in `pins`. In `accounting`, `connections` equals the number of MCU
  rows in the CSV that have a net, and equals
  `gpio + non_gpio + duplicate + ignored + rejected`.
- **Evidence:** The `accounting` block and your count of the MCU's rows.
- **Result:** Pass / Fail / Blocked — ______

### B8. The same result from inside Fusion

- **Procedure:** Run `PinmapGen.ulp` on the same schematic. Fill in the
  repository folder, the MCU reference and the MCU type; leave **Strict**
  unticked; choose a new output directory; click **Generate Pinmap**.
- **Expected:** One of the two success dialogs: **Pinmap Generation
  Complete!** if B4 was `matched` and B2 had no warnings; otherwise
  **Pinmap Generated - Review Warnings**, showing the log. Explorer opens
  at the output folder. The `pins` section of the new `pinmap.json` is
  the same as in `OUT\b2\pinmaps\pinmap.json`. The folder also holds
  `auto_netlist.csv` and `pinmapgen_log.txt`.
- **Evidence:** A screenshot of the dialog; `pinmapgen_log.txt`;
  `auto_netlist.csv` (**keep it**); a note that the two `pins` sections
  are the same.
- **Result:** Pass / Fail / Blocked — ______

### B9. Settings are kept

- **Procedure:** After B8, run `PinmapGen.ulp` again and look at the
  dialog. Then cancel.
- **Expected:** The repository folder, the MCU reference, the MCU type,
  the output directory and the format boxes are as you last generated
  with. (Settings are saved when a generation starts, not when the
  dialog is cancelled.)
- **Evidence:** A screenshot of the reopened dialog.
- **Result:** Pass / Fail / Blocked — ______

---

## C. Failure handling

A failed run must look failed, must explain itself, and must not damage
files from a good run. C1 to C8 use the command line; C9 uses Fusion.

`GOOD` is the CSV from A3 if B2 succeeded with it; otherwise use
`examples\simple_led\netlist.csv` with `--mcu rp2040 --mcu-ref U1`.

### C1. An unknown pin stops the run

- **Procedure:** Copy `GOOD` to `bad_pin.csv`. Change one MCU pin name to
  `ZZ9`. Generate into `OUT\c1`. Then run the same command again with
  `--diagnostics-file OUT\c1-report.json` added.
- **Expected:** Exit code 3. `ERROR [E201]` with the line number, the
  net and the name `ZZ9`, and a hint. The text "No output files were
  written". `OUT\c1` has no `pinmaps` and no `firmware` folder. The
  report file exists and lists the same error with `"code": "E201"`.
- **Evidence:** The console text; the report file.
- **Result:** Pass / Fail / Blocked — ______

### C2. One pin on two nets stops the run

- **Procedure:** Copy `GOOD` to `conflict.csv`. Give two rows of the MCU
  the same pin name and different nets. Generate into `OUT\c2`.
- **Expected:** Exit code 3. `ERROR [E301]` naming the pin and both
  nets. Nothing written.
- **Evidence:** The console text.
- **Result:** Pass / Fail / Blocked — ______

### C3. One net on two pins is kept whole

- **Procedure:** Copy `GOOD` to `shared.csv`. Give two rows of the MCU
  the same net name on different pins. Generate into `OUT\c3`. Then
  generate again into `OUT\c3s` with `--strict`.
- **Expected:** Without `--strict`: exit code 0 and `WARNING [W305]`;
  `pinmap_arduino.h` has `<NET>_1` and `<NET>_2` and no plain `<NET>`;
  index 1 is the pin that sorts first (`GP2` before `GP10`). With
  `--strict`: exit code 3, nothing written.
- **Evidence:** The `#define` lines; both console texts.
- **Result:** Pass / Fail / Blocked — ______

### C4. A board label is refused

- **Procedure:** Create `label.csv` with exactly these two lines:

  ```
  RefDes,Pin,Component,Net
  U1,D13,ATMEGA328P,LED
  ```

  Run `python -m tools.pinmapgen.cli --csv label.csv --mcu atmega328p --mcu-ref U1 --out-root OUT\c4`.
- **Expected:** Exit code 3. `ERROR [E205]` saying that `D13` is an
  Arduino board label and that on the Arduino Uno it is `PB5`. Nothing
  written. (In 0.5.2 this was mapped silently.)
- **Evidence:** The console text.
- **Result:** Pass / Fail / Blocked — ______

### C5. No Arduino header for nRF52840

- **Procedure:** Create `nrf.csv`:

  ```
  RefDes,Pin,Component,Net
  U1,P0.13,NRF52840,LED
  ```

  Run with `--mcu nrf52840 --mcu-ref U1 --out-root OUT\c5`. Then run
  again with `--no-arduino` and `--out-root OUT\c5b`.
- **Expected:** First run: exit code 3, `ERROR [E402]` explaining that
  nRF52840 pin numbers depend on the board, with the hint to use
  `--no-arduino`; nothing written. Second run: exit code 0; `OUT\c5b`
  has `pinmap.json`, its manifest, the MicroPython module and
  `PINOUT.md`, and **no** `pinmap_arduino.h`.
- **Evidence:** Both console texts; a listing of `OUT\c5b`.
- **Result:** Pass / Fail / Blocked — ______

### C6. `--ignore-pin` cannot hide a real pin

- **Procedure:** With `examples\simple_led\netlist.csv`, run
  `python -m tools.pinmapgen.cli --csv examples\simple_led\netlist.csv --mcu rp2040 --mcu-ref U1 --ignore-pin GP5 --out-root OUT\c6`.
- **Expected:** Exit code 3. `ERROR [E206]` saying the request was
  refused because `GP5` is an RP2040 pin. Nothing written.
- **Evidence:** The console text.
- **Result:** Pass / Fail / Blocked — ______

### C7. A failed run does not damage a good one

- **Procedure:**
  1. Generate from `GOOD` into `OUT\c7`. Note the `id` under
     `generation` in `pinmap.json`.
  2. Put a file of your own in it: `OUT\c7\firmware\my_notes.txt`.
  3. Generate from `bad_pin.csv` (C1) into the same `OUT\c7`.
  4. Open `OUT\c7\firmware\docs\PINOUT.md` in Word, so that Windows
     locks it. Generate from `GOOD` into `OUT\c7`.
  5. Close Word. Generate from `GOOD` once more.
- **Expected:** After step 3: exit code 3; every generated file is
  unchanged (same generation id); a new file
  `OUT\c7\pinmaps\LAST_RUN_FAILED.txt` says the files are from an
  earlier run. After step 4: exit code 1 with `FATAL [F011]` or
  `[F012]`; every file still unchanged; no half-written file and no
  `.pinmapgen-txn` folder left behind. After step 5: exit code 0;
  `LAST_RUN_FAILED.txt` is gone. `my_notes.txt` is untouched throughout.
- **Evidence:** The generation id after steps 1 and 3; the text of
  `LAST_RUN_FAILED.txt`; the console text of step 4; a listing of
  `OUT\c7` after step 4.
- **Result:** Pass / Fail / Blocked — ______

### C8. Files from a forced run cannot be mistaken for good ones

- **Procedure:** After C7, generate from `bad_pin.csv` into `OUT\c7`
  with `--allow-errors`. Look at the folder. Then generate from `GOOD`
  into `OUT\c7` again.
- **Expected:** First run: exit code 3. New files appear only under
  `OUT\c7\pinmapgen-invalid\`; `pinmap_arduino.h` there contains a line
  beginning `#error "PinmapGen: INVALID`; the good files in `OUT\c7` are
  unchanged, and `pinmaps\LAST_RUN_FAILED.txt` is back, as after any
  failed run. Second run: exit code 0, and the console prints a line
  beginning "Note:" which says that `pinmapgen-invalid` still holds
  INVALID artifacts from an earlier run and is not part of this result.
  The folder is still there; PinmapGen never deletes it. Delete it
  yourself.
- **Evidence:** A listing of `OUT\c7`; the `#error` line; the "Note:"
  line.
- **Result:** Pass / Fail / Blocked — ______

### C9. The Fusion dialogs tell the truth

- **Procedure:** In Fusion, work through **Test F9** of
  [docs/FUSION_TEST_GUIDE.md](../../FUSION_TEST_GUIDE.md), cases F9a to
  F9l. For each case write down the dialog **title** and whether files
  appeared.
- **Expected:** As the table in that guide says. The four that matter
  most:

  | Case | The dialog title must be | And the ULP must not |
  |------|--------------------------|----------------------|
  | F9a clean design | "Pinmap Generation Complete!" or "Pinmap Generated - Review Warnings" (see the note under the table in the guide) | — |
  | F9c a net on two pins, **Strict** ticked | "Pinmap NOT Generated - Validation Failed" | say success |
  | F9d one pin on two nets | "Pinmap NOT Generated - Validation Failed" | say success, or leave new files |
  | F9e wrong MCU reference | "Pinmap NOT Generated - Fatal Error" | say success |

- **Evidence:** A screenshot of each dialog; `pinmapgen_log.txt` for each
  failing case.
- **Result:** Pass / Fail / Blocked — ______ (per case, in your notes)

A dialog that says success after a failed run, a script error, or a title
that does not match is a release blocker for the ULPs.

**One question for the whole section:** would a student understand each
message without help? Note every message that would not be understood.

---

## D. Physical hardware verification

No generated file has ever been run on a board. Use the board that the
schematic of section B describes. Choose the path that fits it:

- **Arduino** (D1 to D3): RP2040, ESP32 family, STM32, and the Uno, Mega
  2560 and Zero. For other ATmega328P, ATmega2560 or SAMD21 boards the
  header's numbers are not valid; the header says which board it is for.
  There is no Arduino header for nRF52840 and ATSAMD51.
- **MicroPython** (D4): RP2040, ESP32 family, and other boards with a
  MicroPython port.

Do at least one path. Record the board, the core or firmware version,
and the tool you used to load it.

### D1. An output goes to the right pin

- **Procedure:** In a new Arduino sketch folder, copy
  `firmware\include\pinmap_arduino.h` from B2 or B8. Write a sketch that
  includes it and toggles one net that drives something you can see or
  measure (an LED, or a pin you can probe), using the constant for that
  net:

  ```cpp
  #include "pinmap_arduino.h"
  void setup() { pinMode(LED_STATUS, OUTPUT); }
  void loop() { digitalWrite(LED_STATUS, !digitalRead(LED_STATUS)); delay(500); }
  ```

  Replace `LED_STATUS` with a constant from your header. Build and load.
- **Expected:** The sketch compiles with no warning from
  `pinmap_arduino.h`. The pin that toggles is the one the schematic
  connects to that net, and no other.
- **Evidence:** The sketch; the build output; a photo, a short video or
  a scope or meter reading; the net, the constant and the physical pin.
- **Result:** Pass / Fail / Blocked — ______

### D2. Three more pins, spread over the chip

- **Procedure:** Repeat D1 for three more nets: choose pins far apart in
  number, on different ports where the chip has ports, and at least one
  whose GPIO number differs from its pad number. Probe the pin; do not
  rely on an LED being on the right net.
- **Expected:** Each time, the pin that toggles is the one in the
  schematic.
- **Evidence:** For each: net, constant, value in the header, pin
  probed.
- **Result:** Pass / Fail / Blocked — ______

A pin map can be right for the first pins and wrong for the rest (an
offset, a pad taken for a GPIO, a port mix-up). Four pins on different
parts of the chip is the least that makes such an error visible.

### D3. An input is read from the right pin

- **Procedure:** Choose a net with a button or a pin you can tie high and
  low. Print `digitalRead(<CONSTANT>)` over serial, with
  `pinMode(<CONSTANT>, INPUT_PULLUP)` if the circuit needs it.
- **Expected:** The printed value follows that pin and no other.
- **Evidence:** The serial output for both states.
- **Result:** Pass / Fail / Blocked — ______

### D4. The MicroPython module

- **Procedure:** Copy `firmware\micropython\pinmap_micropython.py` to a
  board that runs MicroPython. In the REPL:

  ```python
  import pinmap_micropython as pm
  led = pm.pin_out(pm.LED_STATUS)
  led.value(1)
  led.value(0)
  ```

  Replace `LED_STATUS` with a constant from your module. Repeat for an
  input with `pm.pin_in(pm.<CONSTANT>)` and `.value()`.
- **Expected:** The import succeeds. The output drives the pin of that
  net; the input reads the pin of that net.
- **Evidence:** The REPL session; the MicroPython version
  (`import sys; sys.version`); what you observed on the pins.
- **Result:** Pass / Fail / Blocked — ______

### D5. An invalid header cannot be built

- **Procedure:** Copy `pinmap_arduino.h` from `OUT\c7\pinmapgen-invalid`
  (C8; generate it again if you deleted the folder) into a sketch folder
  and build any sketch that includes it.
- **Expected:** The build stops with the error
  `PinmapGen: INVALID - this pin map FAILED validation ...`.
- **Evidence:** The build output.
- **Result:** Pass / Fail / Blocked — ______

---

## E. Regeneration

A pin map is regenerated every time the schematic changes. These tests
check that the new files replace the old ones completely and that
nothing else is disturbed.

### E1. A change in the schematic arrives in the firmware files

- **Procedure:** In Fusion, move one signal of the MCU to another free
  GPIO. Generate again into the folder of B8 (with the ULP) or export
  and run the CLI into `OUT\b2`. Compare with the files from before.
- **Expected:** In `pinmap.json`, `pinmap_arduino.h`,
  `pinmap_micropython.py` and `PINOUT.md` that net now has the new pin,
  and nothing else has changed. The generation id is new, and it is the
  same in all files and in `pinmaps\pinmap.manifest.json`.
- **Evidence:** The net, the old and the new pin; the generation id from
  two of the files. If you did section D: build again and confirm that
  the new pin toggles.
- **Result:** Pass / Fail / Blocked — ______

Undo the change in the schematic afterwards, or keep it, as you prefer.

### E2. The same input gives the same files

- **Procedure:** Generate from `GOOD` twice with `--reproducible`, into
  `OUT\e2a` and `OUT\e2b`. Compare the folders:
  `fc /b` file by file in `cmd`, or a folder comparison tool.
- **Expected:** Every file is identical, including the manifest.
- **Evidence:** The comparison output.
- **Result:** Pass / Fail / Blocked — ______

### E3. A format that is no longer wanted is removed, an edited file is kept

- **Procedure:**
  1. Generate from `GOOD` into `OUT\e3` with `--mermaid`, then again
     without `--mermaid`.
  2. Generate with `--mermaid` again, edit
     `OUT\e3\firmware\docs\pinout.mmd` by hand, and generate without
     `--mermaid`.
- **Expected:** Step 1: the second run reports `NOTICE [N501]` and
  `pinout.mmd` is gone. Step 2: the last run reports `WARNING [W501]`
  and your edited file is still there.
- **Evidence:** Both console texts.
- **Result:** Pass / Fail / Blocked — ______

### E4. Only the chosen formats are written

- **Procedure:** Generate from `GOOD` into the empty folder `OUT\e4`
  with `--no-arduino --no-markdown`.
- **Expected:** Only `pinmaps\pinmap.json`,
  `pinmaps\pinmap.manifest.json` and
  `firmware\micropython\pinmap_micropython.py` exist.
- **Evidence:** A listing of `OUT\e4`.
- **Result:** Pass / Fail / Blocked — ______

### E5. Regenerating from Fusion over an existing folder

- **Procedure:** Run `PinmapGen.ulp` twice in a row with the same output
  directory and no change to the schematic.
- **Expected:** The same success dialog both times. No error about
  existing files. The second set of files differs from the first only in
  the generation time and id.
- **Evidence:** The two dialog titles; the two generation ids.
- **Result:** Pass / Fail / Blocked — ______

---

## Real exports to keep as test fixtures

The test suite has **no file that Fusion wrote**. Each file below, once
you are satisfied that PinmapGen handled it correctly, should become a
permanent regression fixture in `tests/fixtures/`. They are listed in
order of value. Remove anything confidential first: net names can be
changed; the header line, the pin names, the `Component` text and the
structure are what matter.

| # | File | From | Why it matters |
|---|------|------|----------------|
| 1 | The CSV written by `export_netlist.ulp` for a full MCU symbol, with supply and ground pins | A3 | Fixes the real header line, the real pin-name spelling of your library, and the real `Component` text. Highest value. |
| 2 | `auto_netlist.csv` written by `PinmapGen.ulp` for the same schematic | B8 | Confirms that the two exporters write the same thing. |
| 3 | An export whose `Component` text does **not** contain the chip's part number (a module or a generic symbol), if you have one | B4 | The identity check's "not established" case with real text. |
| 4 | An export whose `Component` text was reported wrongly (`mismatch` or `uncertain` with the right profile), if that happens | B4 | A defect to fix, and then a test that it stays fixed. |
| 5 | One export for each MCU family you teach with (RP2040, ESP32, STM32, AVR), each a full symbol | B2 | The non-GPIO pin lists were checked against datasheets, not against your symbols. |
| 6 | An export of a module symbol whose pins carry board names (a Pico, an ESP32 dev-kit, an Arduino board symbol) | B6 | Shows what a student's first schematic really contains, and which names are refused. |
| 7 | An export from a symbol whose `Pin` column holds pad numbers, if you have such a part | B1 | The case `E202` exists for. |
| 8 | The saved `.sch` file of design 1 | — | Lets the EAGLE reader be checked against the CSV of the same design: the `pins` sections must be equal. |
| 9 | A hierarchical design (with a module), if you use them | — | The hierarchy handling has only seen hand-written files. |

For each, keep together: the export, the exact command, the console
output and the generated `pinmap.json`.

---

## Sign-off

| Question | Answer |
|----------|--------|
| Commit tested | |
| Fusion version / Windows version / Python version | |
| A. The three ULPs load and open (A1 to A4)? | |
| B. A real export generates a correct pin map (B1 to B9)? | |
| B4. `Component` text of your MCU, and the status it gave | |
| C. Every failure looked like a failure (C1 to C9)? | |
| C9. All Test F9 cases as expected? | |
| D. Board and method; pins confirmed on hardware (D1 to D5)? | |
| E. Regeneration behaves (E1 to E5)? | |
| Any message you could not act on? | |
| Any pin of a real symbol refused that should not be? | |
| Real exports saved as fixtures (which)? | |
| Tests marked Fail or Blocked, and why | |
| **Accept 0.6.0?** | |

Until section A has been run, the status of the ULPs is "changed,
reviewed, never run in Fusion". Until section D has been run, no pin map
from 0.6.0 has been confirmed on hardware. 0.6.0 is accepted when you say
so here, not before.
