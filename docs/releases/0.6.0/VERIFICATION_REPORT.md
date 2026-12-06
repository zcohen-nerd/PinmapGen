# PinmapGen 0.6.0 — Verification Report

What was run to check the 0.6.0 implementation candidate, what the results
were, and what was not checked.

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

Ways that remain, all documented and none introduced by this release:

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
