# PinmapGen 0.6.0 — Verification Report

What was run to check the 0.6.0 candidate, what the results were, and what
was not checked.

The report has two parts, because the candidate was checked twice:

- **Part 1 (sections 1 to 11)** is the verification of the first
  implementation candidate, commit `9485cac`. It is kept as written. Where
  the corrective pass has since changed a statement, a note beginning
  **Corrective pass:** says so and points to Part 2.
- **Part 2 (sections 12 to 23)** is the verification of the corrective
  pass, on commit `79b20d1`. It includes the first runs on Linux and
  macOS (GitHub CI, section 20), the reconciliation of the test and
  reproduction counts (sections 14 and 15), the vendor documents the pin
  data was checked against (section 17), and the current status of every
  acceptance criterion (sections 21 and 22).

**For the current state of the candidate, read Part 2.**

# Part 1 — The first implementation candidate (`9485cac`)

## 1. Scope

- **Baseline:** commit `fceeb6c` (PinmapGen 0.5.2), the commit the audit
  examined.
- **Candidate:** branch `sprint/0.6.0-data-integrity`. The code in
  `tools/pinmapgen/` and the ULPs does not change after commit `7f7b121`;
  later commits change examples, one test and documentation. Every result in
  the "Candidate" columns below was obtained on the tree of the commit
  that adds this report.
- Everything here is **automated verification on one Windows machine**.
  It is not owner acceptance, and it says nothing about Fusion
  Electronics, hardware, macOS or Linux. Section 11 lists what remains.

## 2. Environments

| Item | Version |
|------|---------|
| Operating system | Windows 11 Pro (10.0.26300), x86-64 |
| Python | CPython 3.11.15, 3.12.4, 3.13.13, 3.14.7 — one clean virtual environment each |
| Extra packages, 3.11 environment only | `jsonschema` 4.26.0, `PyYAML` 6.0.4, `build` 1.6.1, `ruff` 0.17.6 |
| Extra packages, 3.12–3.14 environments | none (standard library only) |
| Node.js (documentation link checker) | 22.20.0 |
| Arduino CLI | 1.5.1, as bundled with the Arduino IDE |
| Arduino cores | `arduino:avr` 1.8.8, `esp32:esp32` 3.3.11 |
| Shell for the CI scripts | Git Bash (GNU bash) |

Not available here: macOS, Linux, Fusion Electronics, any MCU board, a
MicroPython runtime, Arduino cores for RP2040, SAMD, STM32 and nRF52.

## 3. Commands, baseline and final results

Run from the repository root.

| Check | Command | Baseline `fceeb6c` | Candidate |
|-------|---------|--------------------|-----------|
| Test suite, Python 3.11 | `python -W error::ResourceWarning -m unittest discover -s tests` | 392 tests, OK | **668 tests, OK** (0 skipped) |
| Test suite, Python 3.12 | same | not run | **668 tests, OK** (1 skipped) |
| Test suite, Python 3.13 | same | not run | **668 tests, OK** (1 skipped) |
| Test suite, Python 3.14 | same | not run | **668 tests, OK** (1 skipped) |
| Lint | `ruff check tools tests` | 16 findings | 97 findings |
| Documentation links | `node .github/scripts/check-docs.mjs` | — | 36 Markdown files, 9 external URLs, OK |
| Workflow files | parse with PyYAML; `bash -n` on every `run:` script | — | 4 files parse; 33 scripts, 0 syntax errors |

Notes:

- The one skipped test is the second schema validation with the
  `jsonschema` package, which is skipped when that package is not
  installed. It runs, and passes, in the 3.11 environment. The same schema
  checks always run with the validator written in the test file.
- The baseline suite was run on Python 3.11 only, from a clean export of
  `fceeb6c`.
- **Lint went from 16 to 97 findings.** These are style rules from the
  project's `ruff` configuration; none changes behaviour, and CI does not
  run `ruff`. 35 are rule `EM101` on `raise collector.fatal("F0xx", ...)`,
  where the string is a diagnostic code. They were left as they are
  rather than rewritten at the end of the release (finding R06-13).

## 4. Tests added

668 tests = 264 in seven new files + 404 in the files that existed
(392 at baseline; 12 were added there while migrating).

| New file | Tests | Covers |
|----------|-------|--------|
| `test_v060_diagnostics.py` | 36 | diagnostic model, exit codes, `--strict`, `--allow-errors`, one source of truth, console encodings |
| `test_v060_input_fidelity.py` | 58 | CSV records and dialects, numeric pins, no-guess normalisation, non-GPIO pins, RP2350 containment, EAGLE XML, profile pin names |
| `test_v060_conservation_determinism.py` | 19 | every connection accounted for; row order, dialect, hash seed, location |
| `test_v060_transaction.py` | 46 | all-or-nothing publication, rollback, recovery, killed process, lock, stale files, manifest, report-path guard |
| `test_v060_outputs.py` | 39 | JSON schema and contract, provenance, firmware files agree with `pinmap.json`, no invented values, invalid artifacts, hostile text |
| `test_v060_frontends.py` | 39 | watcher against real CLI runs; ULP sources **as text only** |
| `test_v060_packaging.py` | 27 | versions, policy files, release workflow, sdist manifest, documentation against code |

**Existing tests that were changed.** Ten existing test files had
assertions that encoded behaviour this release removes on purpose (for
example "a bare `2` is read as `GP2`", "`A5` becomes `PA5` on STM32G0",
"a pin conflict exits 0", "an unmapped pin is defined as 255"). Each such
assertion was replaced by the opposite expectation and a comment that says
why; none was deleted to make the suite pass, and each migrated test still
checks the valid neighbouring case (for example that `GPIOA5` still
becomes `PA5`). The changes are in commit `093e5cc`.

## 5. The audit's reproductions, before and after

The audit's fixtures were run unchanged against both trees with
`python -m tools.pinmapgen.cli <input> --mcu <mcu> --mcu-ref U1 --out-root <dir>`.
"Files" is the number of files written.

| Finding | Input | 0.5.2: exit, files | 0.6.0: exit, files | 0.6.0 result |
|---------|-------|--------------------|--------------------|--------------|
| PMG-001 | CSV, stray quote swallows rows | 0, 4 | **3, 0** | `E101` |
| PMG-002 | CSV, `Pin Number` column before `Pin Name` | 0, 4 (pad 2 became `GP2`) | 0, 5 | pin name used (`GP0`, `GP1`); pad recorded |
| PMG-002 | CSV, bare numbers | 0, 4 | **3, 0** | `E202`, `E302` |
| PMG-002 | same, `--allow-numeric-pins` | option did not exist | 0, 5 | `N201` per pin |
| PMG-003 | STM32G0, Arduino names (`A5`, `D2`) | 0, 4 | **3, 0** | `E201`, `E302` |
| PMG-003 | SAMD21, `A6` | 0, 4 | **3, 0** | `E201` |
| PMG-004 | RP2350, `ADC0` | 0, 4 | **3, 0** | `E205` |
| PMG-006 | ATmega328P, pin without Arduino number | 0, 4 (`#define ... 255`) | **3, 0** | `E401` |
| PMG-007 | net on two pins | 0, 4 (one pin, by row order) | 0, 5 | `EN_1`, `EN_2`; `W305` |
| PMG-008 | one pin on two nets | 0, 4 | **3, 0** | `E301` |
| PMG-008 | no valid pin at all | 0, 4 | **3, 0** | `E201`, `E302` |
| PMG-009 | full RP2040 symbol, `--strict` | 2, 0 (20 "dropped" pins) | **0, 5** | supply/USB/crystal pins accounted for; `N202` for two decorated names |
| PMG-035 | same connection as `GP5` and `GPIO5`, `--strict` | 2, 0 | **0, 5** | counted once; `I202` in `pinmap.json` |
| PMG-038 | CSV, line break inside a name | 0, 4 | **3, 0** | `E104` |
| PMG-039 | EAGLE, entity expansion | 0, 4 | **1, 0** | `F006` |
| PMG-040 | EAGLE, MCU inside a module | 1, 0 ("no nets found") | 1, 0 | `F007`, says why |
| PMG-047 | CSV, Excel `sep=` line | 1, 0 | **0, 5** | `N101` |
| PMG-047 | CSV, UTF-16 with BOM | 1, 0 | **0, 5** | `N101` |

0.6.0 writes five files where 0.5.2 wrote four because of the manifest.

## 6. Randomised and determinism testing

All of this runs inside the test suite (section 3), on every Python
version.

| Property | How it is tested | Result |
|----------|------------------|--------|
| Every connection is accounted for exactly once | 80 netlists from seeded generators (seeds 0–79), each row with a known outcome: mapped, non-GPIO, duplicate, ignored, rejected, or another part. Counts and pins are compared with `pinmap.json`. | pass |
| Row order does not change the output | One netlist with 17 connections, including a two-pin net, duplicates and non-GPIO pins, in 300 seeded shuffles; all five output files are compared | pass, 300 of 300 identical |
| Dialect does not change the meaning | The same connections written eight ways: comma, semicolon, tab, all fields quoted, CRLF, with BOM, columns reordered, alternative header names. (UTF-16 and the `sep=` line are tested separately in `test_v060_input_fidelity.py`.) | pass, same pins and connectivity digest |
| Hash seed does not change the output | Separate processes with `PYTHONHASHSEED` 0–7 and `random`; all files and the manifest are compared byte for byte | pass |
| Colliding identifiers do not depend on the hash seed | Nine nets competing for three names (`SPI`, `SPI_PIN`, `SPI-PIN`, ...), separate processes, seeds 0–7 and `random` | pass |
| Output location and working directory do not matter | Different output directories, input paths and working directories | pass; no absolute path in any file |
| Committed examples are reproducible | The three examples regenerated in place with the CI command, on Python 3.13 | byte-identical |

Limits: the generators produce RP2040 netlists only. The seeds are fixed,
so each run tests the same cases; that is deliberate (a failure can be
repeated), and it means the tests explore no new input from one run to
the next.

## 7. Failure injection and mutation checks

**Failure injection** (in the suite, `test_v060_transaction.py`):

| Injected failure | Result |
|------------------|--------|
| The file move fails at each step of a first publication (6 steps) | every step: nothing published, no stray file, exit 1 (`F012`) |
| The same at each step of a re-publication (12 steps) | every step: all previous files restored byte for byte |
| The restore itself fails | `F014`, `outputs=inconsistent`, warning file says the set may be mixed; the next run completes the restore (`N502`) |
| The process is killed (`os._exit`) while moving files, first publication and re-publication | warning file is on disk at every step; the next run restores first, including when that run then fails validation |
| An emitter writes nothing, an empty file, a file from another generation, JSON that does not parse or Python that does not compile | refused before anything is published (`F012`) |
| A second run into the same directory while one holds the lock | refused (`F013`); a lock left by a dead process, or a very old one, is cleared with a notice (`N503`) |
| Output directory is a file, a destination is a directory, a file is read-only | refused before anything is replaced (`F011`), previous files intact |
| `--log-file` / `--diagnostics-file` names a generated file | usage error, exit 2, nothing opened |

**Mutation checks.** To check that the tests would notice a broken
safeguard, each safeguard below was disabled in turn (in memory, not in
the source) and the relevant test file run again. A disabled safeguard
must make tests fail.

| Safeguard disabled | Test file | Failing tests |
|--------------------|-----------|---------------|
| Rollback | transaction | 25 of 46 |
| Verification of staged files | transaction | 5 |
| Stale-file handling | transaction | 7 |
| Journal recovery | transaction | 5 |
| Lock | transaction | 6 |
| Destination pre-check | transaction | 2 |
| In-progress warning file | transaction | 2 |
| Restore at the start of every run | transaction | 1 |
| Report-path guard | transaction | 24 |
| Canonical ordering of connections | conservation/determinism | 2 of 18 |
| Duplicate detection | conservation/determinism | 87 failures (incl. sub-tests) |
| CSV record errors `E101`–`E104` | input fidelity | 5 of 58 |
| EAGLE incomplete pin reference `E106` | input fidelity | 8 |
| Sorting in the identifier module | — | **0 at first** |

The last row was a gap: no test noticed. The code was correct, but
nothing would have caught a regression. A test was added (section 6,
"colliding identifiers"); with the sorting disabled, the same nine names
give three different results over hash seeds 0–7, which that test
compares (finding R06-15).

The mutation checks are a one-off experiment, not part of the suite.

**Self-review: can a partly invalid pin map still look successful?**
After the implementation, the question was asked again of the finished
code. What was tried, and what came of it:

| Tried | Outcome |
|-------|---------|
| Kill the process while files are being moved | Was undetected: a mixed set with no warning. Fixed (R06-05, R06-06). |
| Point `--log-file` or `--diagnostics-file` at a generated file | Replaced the file silently. Fixed (R06-08). |
| EAGLE pin reference with no pin name, or on a net with no name | Disappeared silently. Fixed, `E106` (R06-07). |
| A net name containing the status-line text, echoed in a message | The watcher already read the last line only; the ULPs read the first occurrence. Changed in the ULPs, untested there (R06-09). |
| Text that closes a comment or docstring in a generated file | Could escape. Fixed (R06-02). |
| CSV row of the MCU with an empty or missing `RefDes` cell | `E103`; not treated as another part |
| `RefDes` in another letter case or with spaces; `U1` against `U10`, `U11` | Matched correctly; not confused |
| Made-up and board-style names (`X3`, `A7`, `GP99`, `D5`, ...) against all 13 profiles | Rejected unless the profile lists the name. The only board-style names that resolve are the explicit aliases noted under R06-11. |
| A row with a pin and no net | Recorded as unconnected (`I101`), not counted as a connection, not an error — an unconnected pin is normal |

Ways that remain, all documented and none introduced by this release
(**Corrective pass:** the first two and the nRF52840 item are closed; see
sections 16 and 21):

- The part at `--mcu-ref` is not checked against `--mcu`. A profile of
  the wrong chip in the same family (RP2040 for an RP2350, ESP32 for an
  ESP32-S3) can produce a run that succeeds; the `Component` column is
  free text and is not compared (R06-16).
- Board-label aliases on `atmega328p` and `atsamd21` assume one board
  (R06-11).
- RP2350 package (PMG-004), nRF52840 Arduino numbers (PMG-005), and the
  profile data errors the audit found (PMG-013, 014, 015, 026, 027).
  The last group affects warnings about pin capabilities, not which pin
  number is written.

## 8. Packaging, workflows and documentation

| Check | Result |
|-------|--------|
| `python -m build` from a clean export of the tree | sdist and wheel built |
| Wheel contents | 43 files: the package, 13 profile files, metadata; no tests |
| Wheel installed into a new Python 3.12 environment (no other package) | `pinmapgen --version` prints `pinmapgen 0.6.0`; `--list-mcus` lists 13 profiles; a `--strict` generation from the sample netlist writes the six files; `profiles check rp2040` passes; the module is imported from the environment, not from the repository |
| Full suite run from the unpacked sdist, Python 3.11 and 3.13 | **668 tests, OK** |
| Version surfaces | `pyproject.toml`, the package's fallback version and `--version` agree, and `CHANGELOG.md` has a 0.6.0 section (tested). The headers of the regenerated examples and their `pinmap.json` say `PinmapGen 0.6.0`. |
| Runtime dependencies | none (tested) |
| CI step "Failure semantics" run locally under Git Bash | passes: exit codes 1, 1, 3, 3, 0, 0, 3, 3, 2 for its nine cases, and no file published by a failed run |
| Release workflow | static checks only: no `${{ }}` inside a `run:` script, version pattern enforced, one write-scoped permission. **Not executed.** |

The first run of the suite from the sdist **failed** (1 error): a test
reads `.gitignore`, which the sdist did not contain. `MANIFEST.in` and
the manifest test were corrected and the run repeated (finding R06-14).
The figure in the table is from the corrected tree.

## 9. Generated output validation and firmware compilation

**In the suite:**

- `pinmap.json` from each of the 13 built-in profiles validates against
  `docs/pinmap.schema.json`, as do the committed examples and an invalid
  artifact from `--allow-errors`.
- For one RP2040 netlist with 15 constants (including a two-pin net): the
  generated Arduino header is parsed and the generated MicroPython module
  is executed with a stand-in `machine` module; every constant and helper
  is compared with `pinmap.json`, and nothing exists that is not in it.
- For seven MCUs (RP2040, ESP32, ATmega328P, ATmega2560, SAMD21,
  nRF52840, STM32G0): every net has a `#define` and none is `255`. For
  the Uno, six values are compared with the published Uno pinout, not
  with the generator's own table.
- An invalid artifact cannot be used by accident: the header stops at
  `#error`, the Python module raises on import.

This is narrower than "every profile's firmware files are checked": the
detailed comparison is RP2040 only.

**Compiled with real Arduino cores** (outside the suite, on this machine).
Each sketch includes the generated header and uses every pin constant;
warnings were set to `all`.

| Board (FQBN) | Input | Compiles | Warnings from the generated header | Value check |
|--------------|-------|----------|------------------------------------|-------------|
| `arduino:avr:uno` | ATmega328P, 7 constants incl. `EN_1`/`EN_2` | yes | 0 | `static_assert`: `LED_STATUS == LED_BUILTIN == 13`, `BTN_USER == 2`, `ADC_TEMP == A0`, `I2C_SDA == SDA`, `I2C_SCL == SCL`, `EN_1 == 4`, `EN_2 == 5` — pass |
| `arduino:avr:mega` | ATmega2560, 5 constants | yes | 0 | `LED_STATUS == LED_BUILTIN`, `BTN_USER == 2`, `ADC_TEMP == A0`, `UART_TX == 1`, `UART_RX == 0` — pass |
| `esp32:esp32:esp32` | bundled `esp32_netlist.csv`, 14 constants incl. `I2C_SDA_1`/`I2C_SDA_2` | yes | 0 | each constant equals its GPIO number (14 assertions) — pass |
| `esp32:esp32:esp32s3` | ESP32-S3, 5 constants | yes | 0 | 5 assertions — pass |
| `esp32:esp32:esp32c3` | ESP32-C3, 5 constants | yes | 0 | 5 assertions — pass |
| `esp32:esp32:esp32` | header from an `--allow-errors` run | **no, as intended** | — | stops at `#error "PinmapGen: INVALID ..."` |

What this shows and does not show: the header is valid C++ for those
cores, and on the two AVR boards the constants agree with the core's own
names for the same pins. For ESP32 the check only confirms that the
constant is the GPIO number, which is what those cores use. Nothing was
run on a board. Headers for RP2040, RP2350, SAMD21, SAMD51, STM32 and
nRF52840 were **not compiled**; no MicroPython module was run on
MicroPython.

## 10. Release acceptance criteria

**Corrective pass:** this table is the assessment of the first candidate.
RC06-01, 07, 12, 24, 28 and 30 are reassessed in section 22; the others
were re-checked there and stand.

Pass means: shown by the automated evidence named, in the environment of
section 2. "Blocked" means the check needs something this environment
does not have.

| ID | Criterion | Result | Evidence |
|----|-----------|--------|----------|
| RC06-01 | All tests pass | **Pass** | §3: 668 OK on Python 3.11–3.14 (Windows). Not run on macOS or Linux. |
| RC06-02 | Malformed meaningful CSV records cannot silently disappear | **Pass** | `TestCsvRecords`; §5 PMG-001, PMG-038; §7 mutation `E101`–`E104` |
| RC06-03 | Pad numbers cannot be mistaken for GPIO identifiers | **Pass** | `TestNumericPins`, `TestCsvHeaderAndDialect`; §5 PMG-002 |
| RC06-04 | Bare numeric pins fail without explicit authorisation | **Pass** | `TestNumericPins`; §5 PMG-002 (`E202`; `--allow-numeric-pins`) |
| RC06-05 | Unsafe catch-all normalisation is eliminated | **Pass** | `TestNoGuessingNormalization` (the seven profiles that had the pattern; the other six never had one); §5 PMG-003 |
| RC06-06 | Every meaningful selected-MCU connection is accounted for | **Pass** | `TestEveryConnectionIsAccountedFor` (80 netlists); `E106` for EAGLE |
| RC06-07 | Recognised non-GPIO connections are distinguishable from invalid drops | **Pass** | `TestNonGpioPins`; §5 PMG-009. The non-GPIO lists of three profiles are unverified against vendor data (§11). |
| RC06-08 | Default generation refuses invalid pin maps | **Pass** | `TestExitCodes`; §5 (exit 3, 0 files) |
| RC06-09 | Strict mode additionally refuses warnings | **Pass** | `TestExitCodes`; CI step "Failure semantics" |
| RC06-10 | The diagnostic override cannot silently publish invalid firmware | **Pass** | `TestAllowErrors`, `TestInvalidArtifactsCannotBeUsedByAccident`; §9 (`#error` stops a real compile) |
| RC06-11 | Exit codes match the documented contract | **Pass** | `TestExitCodes`, `TestDocumentationMatchesTheCode`; §8 |
| RC06-12 | All interfaces derive status from the same diagnostic model | **Pass** for CLI, log, report file, `pinmap.json`, watcher. **Blocked** for the ULPs. | `TestOneSourceOfTruth`, `TestWatcher*`. The ULPs read the exit code and status line by design, but were not run in Fusion. |
| RC06-13 | Multi-pin net behaviour is deterministic and does not discard connectivity | **Pass** | `TestMultiPinNets`; §5 PMG-007; §9 (compiled) |
| RC06-14 | Reproducible generation is demonstrated with recorded experiments | **Pass** | §6 |
| RC06-15 | Equivalent connectivity is semantically identical across row orders and hash seeds | **Pass** | §6 (300 shuffles; seeds 0–7 and random) |
| RC06-16 | Output failures cannot leave an apparently successful mixed set | **Pass** | §7. A failed restore or a killed process can leave a mixed set, but never an apparently successful one: the warning file is present and the status is `inconsistent`. |
| RC06-17 | Previously valid outputs and unrelated user files are protected | **Pass** | `TestPublicationIsAllOrNothing`, `TestStaleArtifacts`, `TestReportPathsCannotClobberOutputs` |
| RC06-18 | Stale generated artifacts are managed or identified | **Pass** | `TestStaleArtifacts` (`N501`, `W501`), `TestFailedRunsDoNotLookCurrent` |
| RC06-19 | The JSON schema is versioned, published and validated | **Pass** | `docs/pinmap.schema.json`; `TestSchemaFile`, `TestPinmapJsonContract`; `jsonschema` 4.26.0 |
| RC06-20 | Artifacts have source and profile provenance | **Pass** | `TestProvenance` |
| RC06-21 | Console encoding limits cannot crash valid generation | **Pass** | `TestConsoleEncoding` (eight encodings, each in its own process) |
| RC06-22 | Unsafe XML is rejected without breaking legitimate EAGLE inputs | **Pass** | `TestEagleXml`; §5 PMG-039. "Legitimate" is the bundled sample and hand-written fixtures; no schematic saved by Fusion was available. |
| RC06-23 | Wheel and sdist installation and verification succeed | **Pass** | §8 (Windows only) |
| RC06-24 | Release workflow input handling is secured | **Pass** by static check. Execution **Blocked**. | `TestReleaseWorkflow`; §8. Running it would publish a release. |
| RC06-25 | Documentation and examples reflect actual behaviour | **Pass** | `TestDocumentationMatchesTheCode`; link checker; examples regenerate byte-identically. The tests check named facts, not all prose. |
| RC06-26 | Version surfaces report 0.6.0 | **Pass** | `TestVersionConsistency`; §8 |
| RC06-27 | Every resolved finding has reproducible verification evidence | **Pass** | [FINDINGS_DISPOSITION.md](FINDINGS_DISPOSITION.md): each finding marked "Resolved, verified" names its tests. PMG-009 and PMG-029 are marked "awaiting external verification" for that reason. |
| RC06-28 | Known-invalid mappings outside the scope have safe containment or documented release-blocking status | **Pass**, with one decision for the owner | PMG-004: `E205`. PMG-006: `E401`, no `255`. **PMG-005 is contained by a warning only** (`W401`, which blocks `--strict`); it is recorded as a release decision for the owner (implementation report, section 10). |
| RC06-29 | Remaining Fusion and hardware verification requirements are explicitly identified | **Pass** | §11; [OWNER_ACCEPTANCE_CHECKLIST.md](OWNER_ACCEPTANCE_CHECKLIST.md) |
| RC06-30 | No unauthorised feature expansion, licensing change, repository setting change or publication | **Pass** | No push, tag, release, merge or settings change was made; the licence text is unchanged; no MCU family, parser or dependency was added. New options (`--allow-errors`, `--allow-numeric-pins`, `--ignore-pin`, `--diagnostics-file`) exist to state explicitly what the tool used to assume silently. |

## 11. External verification still required

**Corrective pass:** three rows of this table are now done (the non-GPIO
lists, the suite on macOS and Linux, the first run of the CI workflows).
The current list is section 23.

None of the following was done. Each needs the owner or an environment
this work did not have.

| What | Why it matters | Where it is described |
|------|----------------|-----------------------|
| Run both generating ULPs in Fusion Electronics | The result dialogs and the *Strict* checkbox were changed and have never been executed. The ULP language was written from documentation, without a compiler. | `docs/FUSION_TEST_GUIDE.md`, Test F9; checklist section F |
| Run a real Fusion CSV export and a real saved schematic through the CLI | Every fixture is synthetic. Whether Fusion's export writes pin names, and what a real symbol's supply pins are called, is unconfirmed. | checklist section B |
| Check the non-GPIO pin lists of `stm32g0`, `atmega328p`, `atmega2560`, and the Pico board-power names in `rp2040` / `rp2350` | Written without a vendor symbol or datasheet to check against. A wrong name there turns into a clear error (`E201`), not into a wrong pin. | findings register, PMG-009 |
| Hardware: flash a generated pin map and toggle a pin | Nothing ran on a board. | checklist section B |
| Compile for RP2040, SAMD, STM32, nRF52; run the Python module on MicroPython | Cores and runtime were not installed. | §9 |
| Run the suite on macOS and Linux | Only Windows was used. The CI matrix covers both but has not run on this branch. | — |
| First run of the changed GitHub workflows | They were parsed and syntax-checked, not executed. | §8 |
| Behaviour of the output transaction on network and cloud-synchronised folders | Not tested; file moves and locks can behave differently there. | findings register, PMG-011 |

# Part 2 — The corrective pass (`79b20d1`)

## 12. Scope, commits and environments

- **Starting commit:** `9485cac8c6452f9984d2d65881f7dc821547a31f`, the
  first implementation candidate. Before anything was changed, its suite
  was run again from a clean export on all four Python versions: 668
  tests, OK on each (0 skipped on 3.11, 1 skipped on 3.12 to 3.14), as
  Part 1 reported.
- **Verified commit:** `79b20d1f90d11beb0b0a553447c50a51526cde48`. Every
  local result in Part 2 was obtained from a clean export of that commit,
  and the CI results in section 20 are for that commit.
- **Later commits** on the branch change only documentation: the reports
  in this folder and the manual test guide `docs/FUSION_TEST_GUIDE.md`.
  CI runs on them as well; because a report cannot contain the address of
  a CI run on its own commit, those runs are linked from the pull request
  (section 20).

| Commit | Contents |
|--------|----------|
| `ac97bbc` | code, profiles, schema, tests |
| `34e434d` | one test made independent of other test runs |
| `3b8b2b1` | roadmap |
| `49575b6` | user documentation, changelog, migration guide |
| `79b20d1` | regenerated examples |

The five commits are a split for review. The suite was run on the tree of
`79b20d1`; the intermediate commits were not tested one by one, and
`ac97bbc` alone fails the tests that compare the documentation with the
code, which `49575b6` brings back into step.

**Environments**

| Where | What |
|-------|------|
| Local | The machine and tools of section 2 (Windows 11, CPython 3.11.15 / 3.12.4 / 3.13.13 / 3.14.7, Arduino CLI 1.5.1 with `arduino:avr` 1.8.8 and `esp32:esp32` 3.3.11). |
| GitHub CI | `ubuntu-latest`, `windows-latest`, `macos-latest`, each with Python 3.11, 3.12, 3.13 and 3.14 (GitHub-hosted runners; section 20). |

Still not available: Fusion Electronics, any MCU board, a MicroPython
runtime, Arduino cores for RP2040, SAMD, STM32 and nRF52.

## 13. Commands and results

| Check | Command | First candidate `9485cac` | Corrected `79b20d1` |
|-------|---------|---------------------------|---------------------|
| Test suite, Python 3.11, Windows | `python -W error::ResourceWarning -m unittest discover -s tests` | 668 tests, OK | **742 tests, OK** (0 skipped) |
| Test suite, Python 3.12, 3.13, 3.14, Windows | same | 668 tests, OK (1 skipped) | **742 tests, OK** (1 skipped) on each |
| Test suite from the unpacked sdist, Python 3.11 and 3.13 | same | 668 tests, OK | **742 tests, OK** |
| Test suite on Linux, macOS and Windows runners | CI, section 20 | not run | **742 tests, OK** on all 12 combinations |
| Lint | `ruff check tools tests` | 97 findings | 94 findings (section 18) |
| Documentation links | `node .github/scripts/check-docs.mjs` | 36 files, OK | 37 Markdown files, 9 external URLs, OK |
| Workflow files | parse with PyYAML; `bash -n` on every `run:` script | 4 files, 33 scripts, 0 errors | unchanged by the corrective pass (no file under `.github/` was modified); re-checked, same result |
| Committed examples | regenerate with the CI command, then `git status` | byte-identical | byte-identical (Python 3.11 and 3.13) |

Each of the four local suite runs used its own export of the commit. The
first attempt ran four suites from one working tree at the same time, and
one test failed on Python 3.14 with a Windows sharing violation: a test
from 0.5.2 wrote a file with a fixed name inside the checkout. That is a
defect of the test, not of the product; the test now uses a temporary
directory (R06-23, commit `34e434d`). The figures above are from the runs
after that change.

The skipped test on 3.12 to 3.14 is the same one as in Part 1 (the second
schema validation, which needs the optional `jsonschema` package).

## 14. Test counts reconciled

The first reports gave two figures that look inconsistent: the suite grew
"from 392 to 668" (a difference of 276), and the release has "264 new
tests". Both are correct; they count different things. Counted again from
the three trees, per file:

| | Tests |
|---|------:|
| 0.5.2 (`fceeb6c`): 23 test files | 392 |
| Added in seven **new** files (`test_v060_*.py`) | +264 |
| Added in eight **existing** files while their assertions were migrated | +12 |
| **First candidate (`9485cac`)** | **668** |
| Added in one new file, `test_v060_corrective.py` | +72 |
| Added in `test_toml_profiles.py` | +2 |
| **Corrected candidate (`79b20d1`)** | **742** |

So 392 → 668 is +276 = 264 + 12, and "264 new tests" meant the tests in
new files. The twelve are: `test_csv_parsing` +2, `test_normalize` +2,
`test_p1_fixes` +2, `test_p2_validation_and_outputs` +2,
`test_fixes_46_55` +1, `test_output_visibility` +1,
`test_pin_data_fixes` +1, `test_review_fixes` +1. No test was removed
between any two of the three trees; tests whose expectation changed were
rewritten in place and are counted once.

`test_v060_corrective.py`, by class:

| Class | Tests | Covers |
|-------|------:|--------|
| `TestNrfArduinoIsRefused` | 9 | `E402` in default, `--strict` and `--allow-errors` runs; the other formats are still written with `--no-arduino`; no pin constant in any header |
| `TestArduinoReferenceBoardIsStated` | 2 | the header names the Uno, Mega 2560 or Zero |
| `TestBoardLabelsAreRefused` | 8 | every label of the three reference boards is refused and the message names the right pin; silicon aliases still resolve; no profile maps a board label |
| `TestMcuIdentityRecognition` | 11 | part-number recognition, including look-alikes (`RP2040` against `RP20401`, ESP32 against ESP32-S3 and ESP8266) |
| `TestMcuIdentityOnTheCli` | 9 | mismatch, uncertain, not established and matched, from CSV and EAGLE input; the record in `pinmap.json` |
| `TestIgnorePin` | 11 | what may be ignored, what is refused, unused names, wildcards, traceability in every output |
| `TestNonGpioDefinitions` | 14 | the lists against tables written by hand from the datasheets; pins that are also GPIO-capable |
| `TestMultiPinNets` | 4 | every pin in every output, same order, row-order independence, collisions |
| `TestRetainedInvalidArtifacts` | 4 | isolation, labelling, the note on a later successful run, nothing deleted |

Six existing test files had assertions that described behaviour the
corrective pass replaced (for example "`D13` on ATmega328P is `PB5`",
"nRF52840 writes `#define LED 13` with a warning", "`--ignore-pin GP5`
succeeds"). Each was changed to the new expectation; none was deleted or
weakened to make the suite pass.

## 15. Audit reproductions reconciled

The first release summary said the defect was shown in "17 of 17"
reproductions on 0.5.2 and in "0 of 18" on 0.6.0. The two totals differ
because one of the 18 cases cannot be run on 0.5.2: it uses the option
`--allow-numeric-pins`, which 0.5.2 does not have. Neither figure was
wrong, and neither has been changed.

- **17** = cases run on 0.5.2. Twelve reported success wrongly, four
  failed wrongly, one failed without saying why.
- **18** = cases run on 0.6.0: the same 17, plus the opt-in case.

All 18 were run again on the corrected candidate. "Files" is the number of
files written (0.6.0 writes a manifest, so a successful run has five where
0.5.2 had four). "First" is the first candidate, `9485cac`.

| Case | Finding | Expected | 0.5.2: exit, files | First: exit, files | Corrected: exit, files, codes | Result |
|------|---------|----------|--------------------|--------------------|-------------------------------|--------|
| PMG-001 | PMG-001 | A CSV with a stray quote is refused | 0, 4 — success, wrongly | 3, 0 | 3, 0 — `E101` | as expected |
| PMG-002a | PMG-002 | The pin name is used, not the pad column | 0, 4 — success, wrongly (pad 2 became `GP2`) | 0, 5 | 0, 5 — `GP0`, `GP1` | as expected |
| PMG-002b | PMG-002 | Bare numbers are refused | 0, 4 — success, wrongly | 3, 0 | 3, 0 — `E202`, `E302` | as expected |
| PMG-002c | PMG-002 | Bare numbers are accepted only with the explicit option, and said so | not runnable (no such option) | 0, 5 | 0, 5 — `N201` | as expected |
| PMG-003a | PMG-003 | Arduino names on STM32G0 are refused | 0, 4 — success, wrongly | 3, 0 | 3, 0 — `E201`, `E302` | as expected |
| PMG-003b | PMG-003 | `A6` on SAMD21 is refused | 0, 4 — success, wrongly | 3, 0 | 3, 0 — `E201`, `E205`, `E302` | as expected |
| PMG-004 | PMG-004 | `ADC0` on RP2350 is refused | 0, 4 — success, wrongly | 3, 0 | 3, 0 — `E205` | as expected |
| PMG-006 | PMG-006 | A pin with no Arduino number is not written as 255 | 0, 4 — success, wrongly (`#define ... 255`) | 3, 0 | 3, 0 — `E401` | as expected |
| PMG-007a | PMG-007 | A net on two pins keeps both pins, independent of row order | 0, 4 — success, wrongly (one pin, by row order) | 0, 5 | 0, 5 — `EN_1`, `EN_2`, `W305` | as expected |
| PMG-008a | PMG-008 | One pin on two nets is refused | 0, 4 — success, wrongly | 3, 0 | 3, 0 — `E301` | as expected |
| PMG-008b | PMG-008 | A netlist with no valid pin is refused | 0, 4 — success, wrongly | 3, 0 | 3, 0 — `E201`, `E302` | as expected |
| PMG-009 | PMG-009 | A full RP2040 symbol passes `--strict` | 2, 0 — failed, wrongly | 0, 5 | 0, 5 — `N202` | as expected |
| PMG-035 | PMG-035 | The same connection written twice passes `--strict` | 2, 0 — failed, wrongly | 0, 5 | 0, 5 | as expected |
| PMG-038 | PMG-038 | A line break inside a name is refused | 0, 4 — success, wrongly | 3, 0 | 3, 0 — `E104` | as expected |
| PMG-039 | PMG-039 | An EAGLE file that declares entities is refused | 0, 4 — success, wrongly | 1, 0 | 1, 0 — `F006` | as expected |
| PMG-040 | PMG-040 | An MCU inside a module is refused, with the reason | 1, 0 — failed without saying why | 1, 0 | 1, 0 — `F007` | as expected |
| PMG-047a | PMG-047 | A CSV with an Excel `sep=` line is read | 1, 0 — failed, wrongly | 0, 5 | 0, 5 — `N101` | as expected |
| PMG-047b | PMG-047 | A UTF-16 CSV with a byte-order mark is read | 1, 0 — failed, wrongly | 0, 5 | 0, 5 — `N101` | as expected |

Differences between the first and the corrected candidate in these 18
cases: none in exit code or number of files. Fifteen cases now also carry
the notice `N302`, because the audit's fixtures do not name the device in
their `Component` column. (PMG-009's fixture does, and is recorded as
matched; PMG-039 and PMG-040 stop before the check.) PMG-003b now also
reports `E205`: its fixture has `A5` next to `A6`, and `A5` is a Zero
label that the first candidate mapped.

The audit has no reproduction for the other findings; this table is all
of them.

## 16. Cases added by the corrective pass

These are not audit reproductions. Each shows a behaviour of the first
candidate that the corrective pass changed. The inputs were written for
this purpose (synthetic), and each case is also a permanent test.

| Case | Input and command | First candidate `9485cac` | Corrected `79b20d1` |
|------|-------------------|---------------------------|---------------------|
| CP-01 | nRF52840, two pins, default run | exit 0, files written, `W401`; header has `#define LED 13`, `#define BTN 34` | **exit 3, 0 files**, `E402` |
| CP-02 | same, `--no-arduino` | not run | exit 0; JSON, MicroPython, Markdown and manifest written; no header |
| CP-03 | same, `--allow-errors` | not run | exit 3; files only under `pinmapgen-invalid/`; the header has `#error` for the file and for each pin, and no pin constant; a sketch that includes it does not compile |
| CP-04 | ATmega328P with `D13` and `A0` | exit 0; mapped as on the Uno | **exit 3, 0 files**, `E205` twice; messages name `PB5` and `PC0` |
| CP-05 | SAMD21 with `D5` and `SDA` | exit 0; mapped as on the Zero | **exit 3, 0 files**, `E205` twice |
| CP-06 | Component text `ESP32-WROOM-32E`, `--mcu rp2040` | exit 0 | **exit 3, 0 files**, `E303` |
| CP-07 | same, `--mcu esp32s3 --strict` | exit 0 | **exit 3, 0 files**, `E303` |
| CP-08 | same, `--mcu esp32` | not run | exit 0; identity recorded as matched (`I203`) |
| CP-09 | RP2040, `--ignore-pin GP5 --strict` | exit 0; the connection on `GP5` left out with a notice | **exit 3, 0 files**, `E206` |
| CP-10 | STM32G0 with pin name `BOOT1` | exit 0; mapped to `PB2` | **exit 3, 0 files**, `E205` with the reason |

For CP-03 the sketch was compiled with the AVR core, because no nRF52 core
is installed here; it shows only that the preprocessor stops at `#error`.

**`--ignore-pin` in full** (class `TestIgnorePin`):

| The name given to `--ignore-pin` is | Result |
|-------------------------------------|--------|
| a name the profile does not know (for example a mechanical pin `SHIELD`) | left out: `N203`, kind `ignored` in `pinmap.json`, counted in `metadata.accounting`, listed on the console and in `PINOUT.md`; accepted under `--strict` |
| a GPIO, in any spelling the profile accepts | `E206`; the connection is mapped as usual; the run fails |
| a bare number, or a refused board label | `E206`; the connection keeps its own error as well |
| a declared non-GPIO pin (for example `GND`) | no effect; it stays `non_gpio` |
| a name that occurs nowhere on the part | `N204` |
| empty, or contains `*` or `?` | usage error, exit 2, nothing read |

The option therefore cannot reduce the pin map: a connection that the
profile can map is never removed by it, and the accounting identity
`connections = gpio + non_gpio + duplicate + ignored + rejected` holds in
every case (`TestEveryConnectionIsAccountedFor`, 80 generated netlists,
unchanged from Part 1).

**MCU identity in full** (classes `TestMcuIdentity*`):

| Evidence in the input | Status in `pinmap.json` | Diagnostic | Run |
|-----------------------|-------------------------|------------|-----|
| Part text names the profile's device, and nothing else | `matched` | `I203` (in `pinmap.json`; on the console with `--verbose`) | continues |
| Part text names another built-in device or another family | `mismatch` | `E303` | stops |
| Part text names a same-family device without a profile, names two devices, or rows of the part disagree | `uncertain` | `W307` | continues; stops under `--strict` |
| No part text, text with no known part number, or a custom profile | `not-established` | `N302` | continues |

Sources of evidence: the CSV `Component` column; in an EAGLE file the
part's device set, device and value. A match is on the part number; it
does not confirm the package or variant.

## 17. Vendor documents used to check the pin data

Owner decision: non-GPIO pin definitions are to be verified independently
against authoritative sources. Each document below was downloaded from the
address given on 2026-12-06 and read; "SHA-256" is the first 16 hex digits
of the file's digest, so the same file can be identified later. The
profile files cite the same documents next to the lists they support.

| Profile | Document, revision | Where in it | Address | SHA-256 |
|---------|--------------------|-------------|---------|---------|
| `rp2040` | Raspberry Pi RP2040 Datasheet, release 13 | §1.4.2, Table 1 (pin descriptions) | https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf | `a4c31537d6052d2b` |
| `rp2040` (board pins) | Raspberry Pi Pico Datasheet, release 22 | §2.1 (pinout) | https://datasheets.raspberrypi.com/pico/pico-datasheet.pdf | `bc6c12c43cba947c` |
| `rp2350` | Raspberry Pi RP2350 Datasheet, release 9 | §1.2.2, Table 2 | https://datasheets.raspberrypi.com/rp2350/rp2350-datasheet.pdf | `b048edd5bed92643` |
| `rp2350` (board pins) | Raspberry Pi Pico 2 Datasheet, release 5 | §2.1 | https://datasheets.raspberrypi.com/pico/pico-2-datasheet.pdf | `cbcfaf881018c686` |
| `atmega328p` | Microchip DS40002061B, ATmega48A/PA/88A/PA/168A/PA/328/P (2020) | §1.1 (pin descriptions) | https://ww1.microchip.com/downloads/en/DeviceDoc/ATmega48A-PA-88A-PA-168A-PA-328-P-DS-DS40002061B.pdf | `b9b9d83cda56a95d` |
| `atmega2560` | Atmel 2549Q-AVR-02/2014, ATmega640/1280/1281/2560/2561 | §2.3 (pin descriptions) | https://ww1.microchip.com/downloads/en/devicedoc/atmel-2549-8-bit-avr-microcontroller-atmega640-1280-1281-2560-2561_datasheet.pdf | `89db28704377bf06` |
| `atsamd21` | Microchip DS40001882L, SAM D21/DA1 family | pinout and signal description chapters | https://ww1.microchip.com/downloads/aemDocuments/documents/MCU32/ProductDocuments/DataSheets/SAM-D21-DA1-Family-Data-Sheet-DS40001882.pdf | `cd6d39e3e5c2f211` |
| `atsamd51` | Microchip DS60001507N, SAM D5x/E5x family | pinout and signal description chapters | https://ww1.microchip.com/downloads/aemDocuments/documents/MCU32/ProductDocuments/DataSheets/SAM-D5x-E5x-Family-Data-Sheet-DS60001507.pdf | `9a911a0ec57f0a0d` |
| `esp32` | Espressif ESP32 Series Datasheet v5.3; module datasheets ESP32-WROOM-32E/32UE v2.1 and ESP32-PICO-V3 | Table 2-1 (pin overview); module pin definitions | https://www.espressif.com/sites/default/files/documentation/esp32_datasheet_en.pdf | `a7917e6b47528c9d` |
| `esp32s3` | Espressif ESP32-S3 Series Datasheet v2.2; module datasheet ESP32-S3-WROOM-1 v1.8 | pin overview table; module pin definitions | https://www.espressif.com/sites/default/files/documentation/esp32-s3_datasheet_en.pdf | `2d5a7cb7fd559d8d` |
| `esp32c3` | Espressif ESP32-C3 Series Datasheet v2.5; module datasheet ESP32-C3-MINI-1 v2.2 | pin overview table (pin 18 `VDD_SPI`, note 8) | https://www.espressif.com/sites/default/files/documentation/esp32-c3_datasheet_en.pdf | `fede706c39ce663c` |
| `stm32g0` | ST DS12232 Rev 5, STM32G071x8/xB (June 2025) | Table 12 (pin assignment and description) | https://www.st.com/resource/en/datasheet/stm32g071c8.pdf | `a83ee1377da65257` |
| `stm32f411` | ST DS10314 Rev 8, STM32F411xC/xE (January 2024) | Table 8 (pin definitions) | https://www.st.com/resource/en/datasheet/stm32f411ce.pdf | `d1a6c24c17fad99d` |
| `stm32h743` | ST DS12110 Rev 11, STM32H742/H743 (January 2026) | pin definition table | https://www.st.com/resource/en/datasheet/stm32h743vi.pdf | `f6e620179006c8c4` |
| `nrf52840` | Nordic nRF52840 Product Specification v1.1 (4413_417 v1.1, 2019-02-28) | §7.1.1 (aQFN73 ball assignments) | mirror: https://cdn-learn.adafruit.com/assets/assets/000/092/427/original/nRF52840_PS_v1.1.pdf | `c619e336b9c06106` |

For the Arduino pin numbers and the board labels, the cores' own files
were read:

| What | File, version | Used for |
|------|---------------|----------|
| Arduino AVR core 1.8.8 | `variants/standard/pins_arduino.h`, `variants/mega/pins_arduino.h` (the installed core) | all 20 Uno and 70 Mega 2560 entries of the generator's tables compared one by one: no difference; the Uno and Mega labels in the `E205` messages |
| ArduinoCore-samd 1.8.14 | `variants/arduino_zero/variant.cpp` | all 22 entries of the generator's Zero table compared one by one: no difference (the core numbers 46 pins; a pin outside the 22 is refused with `E401`, not guessed); the Zero labels in the `E205` messages |
| Adafruit nRF52 Arduino core 1.7.0 | `variants/feather_nrf52840_express/variant.cpp`, `variants/pca10056/variant.cpp` | confirmation that the two boards number the same pins differently (on the Feather, D13 is P1.09 and the LEDs are P1.15 and P1.10; the DK variant numbers pins as the raw Nordic numbers), which is why no nRF52840 header is generated |

**Results**

- Every name in a `[[non_gpio]]` list is either a pin name from the
  document above, or a spelling that schematic symbols commonly use for
  such a pin (`3V3`, `VCC`, `EP`, `EPAD`, `GND_PAD`, `THERMAL_PAD`, `NC`
  variants, numbered forms such as `VDD_1`). The second kind is marked
  "(convention)" in the profile file, pin group by pin group. Convention
  names are not verified by any document; they are accepted because a
  symbol pin with such a name is not a firmware GPIO on any of these
  parts. No convention name collides with a GPIO name of its profile
  (tested).
- Corrections that came out of the check: `AGND` was missing from the
  Pico board pins; the alias `BOOT1`→`PB2` on STM32G0 was wrong; `VDD_SPI`
  on the ESP32-C3 and the QSPI and USB pins of the RP2040/RP2350 are pins
  the silicon can also use as GPIOs, which the lists did not say
  (findings R06-20, R06-21).
- No name was found in a list that is a GPIO of its part.
- As a mechanical cross-check, each listed name was searched for in the
  text extracted from its chip's datasheet. Names not found there were
  the convention names, the names from the module and board datasheets,
  and `GND` on the three STM32 parts (whose datasheets say `VSS`). This
  search supports the reading of the tables; it does not replace it.

**Limits of this check**

- **nRF52840:** Nordic's own documentation site refused automated
  downloads, so the Product Specification was taken from a third-party
  mirror, and it is v1.1 from 2019, not the current revision. The pin
  list of a released part is unlikely to have changed, but that was not
  confirmed against the current document.
- `stm32g0` was checked against the STM32G071 only; the profile's name
  suggests the whole family.
- The check covers the non-GPIO lists, the board labels and the Arduino
  number tables. It does not cover the capability data of the profiles
  (which pin can do I2C, SPI, ADC and so on): the audit's findings about
  that data (PMG-013, 014, 015, 026, 027) are unchanged and belong to
  0.7.0.
- Datasheets describe the part. What a symbol in the owner's Fusion
  library calls the same pins is not known until a real export is run
  (owner checklist, section B).

## 18. Lint findings classified

Owner decision: defer broad cleanup, correct substantive issues.

`ruff check tools tests` with the project's configuration: 97 findings on
`9485cac` (measured again from a clean export), **94 on `79b20d1`**; 60
are in `tools/`, 34 in `tests/`. The corrective pass added none: the
findings its own new code produced were fixed before it was committed,
and the total is three lower than before. No automatic fixer was used and
the lint configuration was not changed. CI does not run `ruff`.

| Class | Rules (count) | Can it hide a defect? | What was done |
|-------|---------------|-----------------------|---------------|
| Exception message style | `EM101` (35), `EM102` (1), `TRY003` (1) | No. 35 are `raise collector.fatal("F0xx", ...)`, where the string is a diagnostic code. | Left. |
| Strings joined across lines | `ISC004` (11) | Yes, if a comma is missing between two list items. | All 11 sites read: each is one sentence continued on the next line, on purpose. No missing comma. Left. |
| Boolean passed by position | `FBT003` (9) | No. | Left. |
| Unused lambda argument | `ARG005` (8) | Only in tests, in stand-in functions. | Left. |
| `print` | `T201` (4) | No. Three print a warning to the error stream from entry points that have no diagnostic collector; one is in a test. | Left. |
| `os` instead of `pathlib` | `PTH105` (4), `PTH109` (1), `PTH101` (1) | No; equivalent calls. | Left. |
| Randomness and `exec` | `S311` (3), `S102` (2) | Only in tests: seeded generators, and executing the generated module to check it. | Left. |
| Idiom and typing | `PERF401` (3), `RUF005` (2), `PLR0917` (2), `PYI034`, `RUF012`, `B008`, `TC003`, `Q000`, `I001`, `RUF100` (1 each) | No. `RUF100` is an unneeded suppression comment on a file handle that is held for the run and closed in a `finally` block; the handle was checked. | Left. |

The rule sets that report real defects are enabled in the project's
configuration (`E`, `F`, `B`, `BLE`) and report nothing: no unused import
or variable, no undefined name, no bare or blind `except`, no mutable
default argument. **Result: no substantive lint finding was found, so
none was left uncorrected.** The 94 are style, and their cleanup is
deferred.

## 19. Further checks on the corrected candidate

**Mutation checks of the new safeguards.** As in section 7: each safeguard
was disabled in memory, in the test process and in the CLI processes the
tests start, and `test_v060_corrective.py` (72 tests) was run. With
nothing disabled, 0 fail.

| Safeguard disabled | Failing tests |
|--------------------|---------------|
| nRF52840 has no Arduino numbering (`E402`) | 4 |
| Reference board named in the header | 3 (sub-tests) |
| Refused labels in the profiles | 81 (including sub-tests) |
| MCU identity check | 13 |
| Refusal to ignore a known pin (`E206`) | 7 |
| Notice for an unused `--ignore-pin` (`N204`) | 1 |
| Ignored connections listed in `PINOUT.md` | 2 |
| Report of a GPIO-capable non-GPIO pin (`I204`) | 3 |
| Natural pin order in the Mermaid diagram | 1 |
| Note about a retained `pinmapgen-invalid/` | 1 |

Every disabled safeguard was noticed. One-off experiment, not part of the
suite.

**Multi-pin nets** (owner decision: indexed constants approved, subject to
verification). Checked on the corrected candidate:

| Question | Answer | Evidence |
|----------|--------|----------|
| Is every pin of the net in every output? | Yes: `pinmap.json`, the header, the MicroPython module, `PINOUT.md` and the Mermaid diagram | `TestMultiPinNets` |
| Is the index stable? | Yes: natural order of the pin names (`GP2`, `GP3`, `GP10` are 1, 2, 3), whatever the row order | 300 shuffles (section 6); `TestMultiPinNets` |
| Do all outputs use the same order? | Yes, after the Mermaid correction (R06-22) | `TestMultiPinNets` |
| What if `NET_1` is also the name of another net? | Deterministic and unique: the indexed constant gets a further suffix and the rename is reported (`N301`) and recorded in `identifiers` | `TestMultiPinNets` |
| Are role helpers generated for such a net? | No; a helper would have to choose one pin | read in the emitters and observed in generated files; no test asserts this by name. `test_v060_outputs.py::TestFirmwareAgreesWithThePinMap` compares every helper of a netlist that has a two-pin net with `pinmap.json` (section 9). |
| Does `--strict` accept it? | No (`W305`) | section 15, PMG-007a; CI |

A name that collides with an index (a net `BUS` on two pins next to a net
called `BUS_1`) gives a constant such as `BUS_1_2`: correct and unique,
but awkward to read. The identifier scheme was not redesigned (OD-06,
0.7.0).

**Retained invalid artifacts** (owner decision: retention approved,
subject to clear identification and isolation). Checked: an
`--allow-errors` run writes only under `pinmapgen-invalid/`; the published
files of an earlier good run are byte-identical afterwards; each file
there is labelled INVALID, the header stops a compiler, the Python module
raises on import, `pinmap.json` says `"valid": false`; a later successful
run changes nothing in that folder and prints a line saying that the
folder holds artifacts of an earlier failed run. PinmapGen never deletes
it. The policy is in `docs/diagnostics.md`.

**Packaging**

| Check | Result |
|-------|--------|
| `python -m build` from a clean export | sdist and wheel built |
| Wheel contents | 44 files (one more than the first candidate: `identity.py`); 13 profile files; no tests |
| Wheel installed into a new Python 3.12 environment, no other package | `pinmapgen --version` prints `pinmapgen 0.6.0`; 13 profiles listed; a `--strict` generation from a bundled example writes six files; `profiles check rp2040` passes; an nRF52840 run gives `E402`; the module is imported from the environment |
| Suite from the unpacked sdist | 742 tests, OK (Python 3.11 and 3.13) |
| Schema: `TestSchemaFile` and `TestPinmapJsonContract` with `jsonschema` 4.26.0 | 10 tests, OK, none skipped |
| CI steps run locally under Git Bash before pushing | generation and file checks, MCU reference handling, the nine "Failure semantics" cases (exit codes 1, 1, 3, 3, 0, 0, 3, 3, 2): all pass |

**Compiled with real Arduino cores** (local; headers generated by the
corrected candidate; warnings set to `all`):

| Board (FQBN) | Input | Compiles | Warnings from the header | Value check |
|--------------|-------|----------|--------------------------|-------------|
| `arduino:avr:uno` | ATmega328P, 7 constants incl. `EN_1`/`EN_2` | yes | 0 | 8 `static_assert` against the core's own names (`LED_BUILTIN`, `A0`, `SDA`, `SCL`) and numbers: pass |
| `arduino:avr:mega` | ATmega2560, 5 constants | yes | 0 | `static_assert` against the core's names: pass |
| `esp32:esp32:esp32` | bundled `hardware/exports/esp32_netlist.csv`, 14 constants | yes | 0 | 14 assertions: pass |
| `esp32:esp32:esp32s3` | ESP32-S3, 5 constants | yes | 0 | 5 assertions: pass |
| `esp32:esp32:esp32c3` | ESP32-C3, 5 constants | yes | 0 | 5 assertions: pass |
| `arduino:avr:uno` | header from an `--allow-errors` run (unknown pin) | **no, as intended** | — | stops at `#error "PinmapGen: INVALID ..."` |
| `arduino:avr:uno` | nRF52840 header from an `--allow-errors` run | **no, as intended** | — | stops at `#error`; no pin constant is defined |

As in Part 1: this shows valid C++ and agreement with the AVR cores'
names. Nothing ran on a board. No header for RP2040, RP2350, SAMD21 or
STM32 was compiled, and no MicroPython module was run on MicroPython.

## 20. Continuous integration (GitHub)

The branch was pushed and a **draft** pull request opened so that the
workflows run:
https://github.com/zcohen-nerd/PinmapGen/pull/66

These are the first runs of the 0.6.0 code on Linux and macOS.

Results for commit `79b20d1f90d11beb0b0a553447c50a51526cde48`
(2026-12-06):

| Workflow | Run | Result |
|----------|-----|--------|
| Build and Test | https://github.com/zcohen-nerd/PinmapGen/actions/runs/47661610935 | **success**, 15 jobs |
| Validate Pinmaps | https://github.com/zcohen-nerd/PinmapGen/actions/runs/47661610852 | **success** |
| Docs Integrity | https://github.com/zcohen-nerd/PinmapGen/actions/runs/47661610862 | **success** |

Build and Test, by job:

| Job | Result | Tests |
|-----|--------|-------|
| `test`, Ubuntu, Python 3.11 / 3.12 / 3.13 / 3.14 | success ×4 | 742 run, OK, 3 skipped |
| `test`, macOS, Python 3.11 / 3.12 / 3.13 / 3.14 | success ×4 | 742 run, OK, 3 skipped |
| `test`, Windows, Python 3.11 / 3.12 / 3.13 / 3.14 | success ×4 | 742 run, OK, 1 skipped |
| `packaging` (editable install; wheel ships the profiles) | success | — |
| `sdist` (build; suite from the unpacked sdist; schema with `jsonschema`; installed version) | success | 742 run, OK, 2 skipped; schema tests 10, none skipped |
| `validate-comprehensive` (reference handling; exit codes 1, 2, 3; nothing published by a failed run) | success | — |

Skipped tests: on Linux and macOS, two tests that exercise Windows
behaviour (a file held open by another program; paths that differ only in
letter case) and the optional `jsonschema` test; on Windows only the
latter; in the `sdist` job, where `jsonschema` is installed, only the two
Windows tests. Nothing else was skipped and no job was retried.

Validate Pinmaps regenerates the three committed examples on Linux and
requires `git status` to be clean: the examples generated on Windows are
byte-identical on Linux.

**Not run, on purpose:** the release workflow (`release.yml`). It starts
only from a `v*` tag or by hand, and running it would publish a release.
It was not dispatched, no tag was created, and nothing was merged.

**Commits after `79b20d1`** change only this folder and
`docs/FUSION_TEST_GUIDE.md`. The workflows run on
them too; their results are on the pull request's *Checks* tab and are
quoted in the pull request description, which is updated for the last
commit. The table above is not evidence for those commits.

Also done on GitHub, by owner authorisation: **private vulnerability
reporting was enabled** for the repository and the API confirms it
(`enabled: true`). No other repository setting was read for change or
changed: not branch protection, not visibility, not collaborators.

## 21. Corrective-pass acceptance criteria

"Pass" means shown by the evidence named, in the environments of
section 12. "Blocked" means it needs something this work did not have.

| ID | Criterion | Result | Evidence |
|----|-----------|--------|----------|
| CP06-01 | nRF52840 Arduino generation cannot produce normal firmware output | **Pass** | §16 CP-01 to CP-03; `TestNrfArduinoIsRefused`; §19 (does not compile) |
| CP06-02 | Ambiguous board aliases are not silently interpreted | **Pass** | §16 CP-04, CP-05, CP-10; `TestBoardLabelsAreRefused` (every label of three boards; a test that no profile maps a board label) |
| CP06-03 | Definite MCU/profile mismatches are detected where reliable metadata exists | **Pass** | §16 CP-06, CP-07; `TestMcuIdentity*` (CSV and EAGLE). Tested with part texts written for the tests, not with a real Fusion export. |
| CP06-04 | Missing or ambiguous identity is not presented as verified compatibility | **Pass** | status `not-established` / `uncertain` in `pinmap.json`, `N302` / `W307`; the word "matched" appears only with evidence (`TestMcuIdentityOnTheCli`) |
| CP06-05 | Non-GPIO definitions have authoritative verification or safe restrictions | **Pass**, with stated limits | §17: 13 profiles against vendor documents. Limits: nRF52840 from a mirrored older revision; convention names are unverifiable by nature and are marked. An unlisted name fails with `E201`. |
| CP06-06 | Ignored connections remain fully traceable | **Pass** | §16: notice per connection, console total, `pinmap.json` ledger and accounting, `PINOUT.md` (`TestIgnorePin`) |
| CP06-07 | `--ignore-pin` cannot silently defeat conservation checks | **Pass** | §16 CP-09; `E206`; `N204`; accounting identity |
| CP06-08 | Retained invalid artifacts cannot be mistaken for current valid outputs | **Pass** | §19; `TestRetainedInvalidArtifacts`; `TestInvalidArtifactsCannotBeUsedByAccident` |
| CP06-09 | Indexed multi-pin representations are deterministic and complete | **Pass** | §19; `TestMultiPinNets`; §6 |
| CP06-10 | Substantive lint-related reliability issues are addressed | **Pass** | §18: classified; none substantive found |
| CP06-11 | Test and reproduction counts are reconciled | **Pass** | §14, §15 |
| CP06-12 | All tests pass | **Pass** | §13 (Windows, four Pythons, local); §20 (Linux, macOS, Windows, four Pythons each) |
| CP06-13 | Packaging and example-generation checks pass | **Pass** | §19 packaging; §13 examples; §20 `packaging`, `sdist`, Validate Pinmaps |
| CP06-14 | Documentation reflects corrected behaviour | **Pass** | `TestDocumentationMatchesTheCode` (every diagnostic code documented; no removed code mentioned); link checker; the tests check named facts, not all prose |
| CP06-15 | Findings are accurately dispositioned | **Pass** | [FINDINGS_DISPOSITION.md](FINDINGS_DISPOSITION.md), section 6: all 47 and all R06 findings re-checked |
| CP06-16 | Private vulnerability reporting is enabled, or owner action is documented | **Pass** | §20: enabled and confirmed through the API |
| CP06-17 | The candidate is pushed and available, or the access blocker is documented | **Pass** | §20: branch pushed; draft pull request 66 |
| CP06-18 | Cross-platform CI results are recorded against the final candidate | **Pass** for `79b20d1`, the last commit that changes code, tests, profiles, examples or user documentation | §20. The commits after it change only these reports and the manual Fusion test guide; their results are on the pull request. |
| CP06-19 | The owner acceptance checklist is ready | **Pass** | [OWNER_ACCEPTANCE_CHECKLIST.md](OWNER_ACCEPTANCE_CHECKLIST.md), rewritten: sections A to E |
| CP06-20 | No unauthorised release, merge, tag or scope expansion | **Pass** | No merge, tag, release or run of the release workflow; the pull request is a draft; version still 0.6.0; no new profile, dependency, parser or front end; licence unchanged; the only repository setting changed is the one authorised. One new module (`identity.py`) and eight diagnostic codes were added, each for an approved decision. |

None is Fail, Blocked or Not Applicable.

## 22. Release criteria of Part 1, reassessed

All thirty criteria of section 10 were checked again on the corrected
candidate. Twenty-four stand exactly as written. Six change:

| ID | Was | Now | Why |
|----|-----|-----|-----|
| RC06-01 All tests pass | Pass, Windows only | **Pass** on Windows, Linux and macOS | §20 |
| RC06-07 Non-GPIO connections distinguishable from invalid drops | Pass; three lists unverified | **Pass**; all lists checked against vendor documents | §17 |
| RC06-12 All interfaces derive status from the same diagnostic model | Pass for CLI, log, report file, `pinmap.json`, watcher; Blocked for the ULPs | **Unchanged: Pass / Blocked for the ULPs.** The new diagnostics (`E206`, `E303`, `E402` and the others) go through the same collector, so the exit code, console, status line, report file and `pinmap.json` agree for them too (tested). The ULPs read the exit code and status line and need no change for the new codes, but they have still not been run in Fusion. | owner checklist, section A and C |
| RC06-24 Release workflow input handling is secured | Pass by static check; execution Blocked | **Unchanged: Pass by static check; execution Blocked.** The file was not modified in the corrective pass. The other three workflows have now run on GitHub (§20); the release workflow has not, because running it publishes a release. Its first real run will be the release itself. | §20 |
| RC06-28 Known-invalid mappings outside the scope have safe containment or documented release-blocking status | Pass, with one decision for the owner (PMG-005 contained by a warning) | **Pass, without reservation.** PMG-004: `E205`. PMG-005: `E402`, nothing written. PMG-006: `E401`. Board labels: `E205`. | §16 |
| RC06-30 No unauthorised feature expansion, licensing change, repository setting change or publication | Pass; nothing pushed | **Pass.** The branch was pushed and a draft pull request opened, and private vulnerability reporting was enabled; the owner authorised each of these. Nothing was merged, tagged or released. | §20 |

## 23. External verification still required

This replaces section 11. Done since then: the non-GPIO lists were checked
against vendor documents; the suite ran on Linux and macOS; the CI
workflows ran on GitHub.

Not done. Each needs the owner, or an environment this work did not have.

| What | Why it matters | Where it is described |
|------|----------------|-----------------------|
| Run the ULPs in Fusion Electronics | The result dialogs and the *Strict* checkbox were changed in 0.6.0 and have never been executed. The ULP code was written without a compiler; a syntax error would stop the script from loading. | checklist, sections A and C |
| Run a real Fusion CSV export and a real saved schematic through the CLI | Every fixture is synthetic. Whether the export writes pin names, what a real symbol calls its supply pins, and what it writes in the `Component` column (which the new identity check reads) are unconfirmed. | checklist, section B |
| Flash a generated pin map and toggle pins on hardware | Nothing ran on a board. | checklist, section D |
| Compile for RP2040, SAMD and STM32; run the Python module on MicroPython | Cores and runtime were not installed. | §19 |
| Check the nRF52840 pin list against Nordic's current Product Specification | The copy used was v1.1 from a mirror. | §17 |
| First run of the release workflow | Static checks only. | §20 |
| Output transaction on network and cloud-synchronised folders | Not tested. | findings register, PMG-011 |
| The letter-case guard for report paths on macOS | The test for it runs only on Windows; macOS volumes are usually case-insensitive too. | §20 |

What the automated evidence cannot show at all: that a student or
engineer, using a real Fusion project, gets a pin map that matches the
board on the bench. That is the owner's acceptance test, and 0.6.0 is not
accepted until it has been done.
