# PinmapGen 0.6.0 — Findings Disposition Register

Disposition of all 47 findings of the independent audit of PinmapGen 0.5.2
(commit `fceeb6c`), as of the 0.6.0 implementation candidate on branch
`sprint/0.6.0-data-integrity`. Finding identifiers and priorities are the
audit's and are unchanged. Defects found while implementing 0.6.0 have
their own identifiers (`R06-…`) in section 4.

**Status vocabulary**

| Status | Meaning |
|--------|---------|
| Resolved, verified | Fixed; the audit's reproduction now gives the correct result and a permanent automated test covers it. |
| Resolved, awaiting external verification | Fixed and tested as far as this environment allows; one named check needs the owner, Fusion, GitHub or vendor data. |
| Partially resolved | The part assigned to 0.6.0 is done; a named remainder is assigned to a later milestone. |
| Contained | Not fixed. The tool now refuses or flags the known-wrong result instead of presenting it as trustworthy. |
| Unresolved | Not addressed in 0.6.0 (outside its scope). |

"Verified" always means *by automated test in this environment*. Nothing
in this register was verified in Fusion Electronics, on hardware, or with a
real Fusion export — see section 5.

**Where the evidence is.** Test references are `file::Class` under
`tests/`. "Repro" is the audit's reproduction for that finding, re-run
against this branch; the before/after table is in
[VERIFICATION_REPORT.md](VERIFICATION_REPORT.md), section 5.

**Where the changes are.** "Implementation" names the files. The commits
that carry them, on `sprint/0.6.0-data-integrity`:

| Commit | Contents |
|--------|----------|
| `781f761` | sdist manifest, `.gitignore` (PMG-036) |
| `093e5cc` | `tools/pinmapgen/` except the watcher, the 13 profiles, `docs/pinmap.schema.json`, tests (WP-1, WP-2, WP-3) |
| `7c6c0be` | watcher, Fusion ULPs, their tests (parts of PMG-033, PMG-044) |
| `c80a10b` | GitHub workflows (PMG-029, CI checks) |
| `7f7b121` | documentation, `CHANGELOG.md`, `SECURITY.md`, packaging tests (PMG-030, 043, 046) |
| `5240973` | regenerated examples |
| `44fd0b1`, `d3f26e1` | contributing guide; console-encoding test extended |

## 1. Summary

| Status | Count | Findings |
|--------|-------|----------|
| Resolved, verified | 18 | PMG-001, 002, 003, 007, 008, 011, 012, 020, 025, 030, 031, 035, 036, 037, 038, 039, 040, 046 |
| Resolved, awaiting external verification | 2 | PMG-009, 029 |
| Partially resolved | 6 | PMG-028, 032, 033, 043, 044, 047 |
| Contained | 3 | PMG-004, 005, 006 |
| Unresolved (out of 0.6.0 scope) | 18 | PMG-010, 013, 014, 015, 016, 017, 018, 019, 021, 022, 023, 024, 026, 027, 034, 041, 042, 045 |
| **Total** | **47** | |

By the audit's priorities: all four P0 findings are resolved (001, 002,
003) or contained (004). Of the fourteen P1 findings, five are resolved
(007, 008, 011, 012) or resolved awaiting external verification (009), two
are contained (005, 006), and seven are unresolved and out of scope (010,
013, 014, 015, 016, 018, 019).

## 2. Findings in the 0.6.0 scope

### PMG-001 — Malformed CSV rows are discarded and the run still reports success (P0)

| | |
|---|---|
| In scope | Yes (WP-1) |
| Status | **Resolved, verified** |
| Resolution | The CSV reader checks every physical record. An unbalanced quote (`E101`), more fields than the header (`E102`), a missing net or pin on a row of the selected MCU (`E103`), a line break inside a name (`E104`) and a control character in a name (`E105`) are errors that block the run. A damaged row that provably belongs to another part is reported as a notice (`N102`); a pin with no net is recorded as unconnected (`I101`). |
| Implementation | `tools/pinmapgen/bom_csv.py`, `tools/pinmapgen/diagnostics.py` |
| Evidence | `test_v060_input_fidelity.py::TestCsvRecords`; `test_v060_conservation_determinism.py::TestEveryConnectionIsAccountedFor` (80 random netlists balance row for row). Repro PMG-001: exit 0 with files → exit 3, no files. |
| Remaining | None. |

### PMG-002 — Package pad numbers are accepted as GPIO numbers; `--strict` passes (P0)

| | |
|---|---|
| In scope | Yes (WP-2; owner decision OD-03, option A) |
| Status | **Resolved, verified** |
| Resolution | A bare number in the pin column is an error (`E202`); on MCUs whose pins are not numbered it is `E203`. `--allow-numeric-pins` accepts numbers as logical GPIO numbers, with a notice (`N201`) and a record in `pinmap.json`. A `Pad` / `Pin Number` column is read into a separate field and never used to choose a GPIO; a file with a pad column and no pin-name column is refused (`F005`); two columns that map to the same field are refused (`F004`). |
| Implementation | `bom_csv.py`, `mcu_profiles.py`, `profile_loader.py`, `cli.py` |
| Evidence | `test_v060_input_fidelity.py::TestNumericPins`, `::TestCsvHeaderAndDialect`. Repro PMG-002a/b/c. |
| Remaining | Confirm on a real Fusion export that the ULP writes pin names (owner checklist B2). |

### PMG-003 — Catch-all pattern turns Arduino/board labels into port pins without warning (P0)

| | |
|---|---|
| In scope | Yes (WP-2) |
| Status | **Resolved, verified** |
| Resolution | The catch-all normalisation pattern was removed from the seven profiles that had one. A name is accepted only if it is a canonical pin, an explicit alias, an explicit pattern, a declared non-GPIO pin, or a compound symbol name whose parts name exactly one pin (`N202`; more than one is `E204`). Anything else is `E201`. |
| Implementation | `tools/pinmapgen/profiles/*.toml`, `mcu_profiles.py` (`resolve_pin`), `profile_loader.py` |
| Evidence | `test_v060_input_fidelity.py::TestNoGuessingNormalization`, `::TestDecoratedPinNames`. Repro PMG-003a/b: exit 0 → exit 3. |
| Remaining | Explicit board-label aliases that already existed (`D13`→`PB5` in `atmega328p`, `D5`→`PA15` in `atsamd21`) are unchanged. They are correct for the Uno and the Zero and wrong for other boards with the same chip; this belongs to the board-file decision OD-04 (0.7.0). Recorded as R06-11. |

### PMG-007 — A net wired to several MCU pins yields a constant that depends on row order (P1)

| | |
|---|---|
| In scope | Yes (WP-3) |
| Status | **Resolved, verified** |
| Resolution | A net on several MCU pins yields one indexed constant per pin (`NET_1`, `NET_2`, in natural pin order) and no bare constant. The run reports `W305`. Nothing is dropped and the result does not depend on row order. |
| Implementation | `mcu_profiles.py`, `naming.py`, all emitters |
| Evidence | `test_v060_conservation_determinism.py::TestMultiPinNets`, `::TestRowOrderDoesNotMatter` (300 shuffles). Repro PMG-007a. Compiled for AVR and ESP32 (verification report, section 9). |
| Remaining | None. Firmware that used the bare constant must pick an index (migration guide). |

### PMG-008 — Pin conflicts, all-pins-dropped and zero-pin designs exit 0 and write firmware files (P1)

| | |
|---|---|
| In scope | Yes (WP-1; owner decision OD-01, option A) |
| Status | **Resolved, verified** |
| Resolution | Any ERROR blocks the run: exit 3, nothing published. One pin on two nets is `E301`; no usable signal pin is `E302`. `--strict` also blocks on warnings. `--allow-errors` writes INVALID-labelled files to a separate directory and still exits 3. |
| Implementation | `diagnostics.py`, `cli.py`, `mcu_profiles.py` |
| Evidence | `test_v060_diagnostics.py::TestExitCodes`, `::TestAllowErrors`. Repro PMG-008a/b: exit 0 → exit 3. |
| Remaining | None. |

### PMG-009 — Real schematic symbols cannot pass `--strict`; benign and real pin drops are indistinguishable (P1)

| | |
|---|---|
| In scope | Yes (WP-2) |
| Status | **Resolved, awaiting external verification** |
| Resolution | Profiles declare the non-GPIO pins of the MCU symbol (`[[non_gpio]]`: supply, ground, exposed pad, oscillator, reference, reset, debug, USB, flash, RF, no-connect, board power). Such connections are accounted for (`kind: non_gpio`, `I201`) and are not errors; an unknown name is `E201`. The two cases can no longer be confused. `--ignore-pin NAME` excludes a named symbol pin explicitly (`N203`). |
| Implementation | all 13 profile TOMLs, `profile_schema.py`, `profile_loader.py`, `mcu_profiles.py` |
| Evidence | `test_v060_input_fidelity.py::TestNonGpioPins`; fixture `tests/fixtures/v060/rp2040_full_symbol.csv` (synthetic). Repro PMG-009: fails `--strict` → passes `--strict`. |
| Remaining | **External:** the non-GPIO lists of `stm32g0`, `atmega328p` and `atmega2560`, and the Raspberry Pi Pico board-power names in `rp2040`/`rp2350`, were written without a vendor symbol or datasheet to check against. No real Fusion export was available. Owner checklist B5/B7, section G. Corrections belong to the 0.7.0 profile programme. |

### PMG-011 — Generated set can be left mixed when one file cannot be written (P1)

| | |
|---|---|
| In scope | Yes (WP-3) |
| Status | **Resolved, verified** |
| Resolution | All files of a run are written to a staging directory, verified (present, non-empty, carrying the run's generation id), and only then moved into place, the manifest last, under a lock. Any failure restores every file (`F012`). A failed restore is reported as a possible mix (`F014`, `outputs=inconsistent`). A journal lets the next run finish the restore (`N502`). Files of a format that is no longer selected are removed when the manifest shows PinmapGen wrote them and they are unmodified (`N501`), otherwise reported (`W501`). Nothing outside the generator's own paths is touched; no directory is deleted recursively. |
| Implementation | `tools/pinmapgen/transaction.py`, `cli.py` |
| Evidence | `test_v060_transaction.py` (46 tests): a failure injected at each of the 6 / 12 publication steps; a process killed with `os._exit` mid-publication; lock, stale-file, manifest and destination tests. Mutation checks in the verification report, section 7. |
| Remaining | None in software. Behaviour on network drives and on OneDrive-synchronised folders was not tested. |

### PMG-012 — No single diagnostic model (P1)

| | |
|---|---|
| In scope | Yes (WP-1) |
| Status | **Resolved, verified** |
| Resolution | One `DiagnosticCollector` per run. Every message is a typed diagnostic with a stable code, one of five severities, stage, location and hint. The console output, exit code, status line, log, `--diagnostics-file`, `pinmap.json` (`diagnostics`, `metadata.diagnostic_counts`) and the failure marker are all derived from it. |
| Implementation | `tools/pinmapgen/diagnostics.py`, `cli.py`, every parser, profile and emitter |
| Evidence | `test_v060_diagnostics.py::TestDiagnosticModel`, `::TestOneSourceOfTruth`; `test_v060_packaging.py::TestDocumentationMatchesTheCode` (every code is documented; no document names a code that does not exist). |
| Remaining | The legacy summaries `metadata.validation_errors` / `validation_warnings` are kept for compatibility; `diagnostics` is authoritative. Their removal is a 1.0 contract question (OD-08). |

### PMG-020 — `--reproducible` does not make outputs reproducible (P2)

| | |
|---|---|
| In scope | Yes (WP-3) |
| Status | **Resolved, verified** |
| Resolution | Connections are processed in a canonical order; every collection written to a file is sorted. Identical input gives byte-identical output; the same connectivity in a different row order gives the same pin map (only the file digest and the generation id derived from it differ). |
| Implementation | `mcu_profiles.py`, `connections.py`, emitters, `provenance.py` |
| Evidence | `test_v060_conservation_determinism.py::TestRowOrderDoesNotMatter` (300 seeded shuffles), `::TestIdenticalInputGivesIdenticalBytes` (hash seeds 0–7 and random, separate processes; different working directories), `::TestDialectDoesNotChangeTheMeaning`. Mutation: disabling the sort fails these tests. |
| Remaining | None. |

### PMG-025 — `--verbose` crashes with `UnicodeEncodeError` on some consoles (P2)

| | |
|---|---|
| In scope | Yes (WP-0) |
| Status | **Resolved, verified** |
| Resolution | The console streams are reconfigured to replace characters the encoding cannot show; output text was reduced to ASCII where it carried no meaning. |
| Implementation | `cli.py` (`_harden_console`) |
| Evidence | `test_v060_diagnostics.py::TestConsoleEncoding` (cp437, cp850, cp932, cp936, cp949, ASCII, cp1252 and UTF-8, each in its own process). |
| Remaining | None. |

### PMG-029 — Release workflow interpolates untrusted text into shell (P2)

| | |
|---|---|
| In scope | Yes (WP-0) |
| Status | **Resolved, awaiting external verification** |
| Resolution | No `${{ }}` expression remains inside a `run:` script; values pass through `env:`. The version is validated against a pattern before use. Commit subjects are written to a file instead of being interpolated. The workflow refuses a version that has no `CHANGELOG.md` section, no longer rewrites `CHANGELOG.md`, and publishes `SHA256SUMS`. |
| Implementation | `.github/workflows/release.yml` |
| Evidence | `test_v060_packaging.py::TestReleaseWorkflow` (static: parses the file, checks every script). All workflow files parse as YAML and every script passes `bash -n` (verification report, section 8). |
| Remaining | **External:** the workflow was not executed — running it would publish a release, which this assignment forbids. Its first real run is the verification. |

### PMG-030 — Documentation states facts that the code contradicts (P2)

| | |
|---|---|
| In scope | Yes (WP-0) |
| Status | **Resolved, verified** |
| Resolution | README, user guide, usage, troubleshooting, FAQ, workflows, output-format reference, profile README, ULP guide and test guide were corrected against the 0.6.0 code. New: `docs/diagnostics.md`. |
| Implementation | `README.md`, `USER_GUIDE.md`, `docs/*.md`, `fusion_addin/ULP_GUIDE.md`, `tools/pinmapgen/profiles/README.md` |
| Evidence | `test_v060_packaging.py::TestDocumentationMatchesTheCode`; the repository's link checker (`.github/scripts/check-docs.mjs`) passes. |
| Remaining | The tests check specific facts (codes, exit codes, version, options), not all prose. |

### PMG-031 — `pinmap.json` has no schema version and no input provenance (P2)

| | |
|---|---|
| In scope | Yes (WP-3) |
| Status | **Resolved, verified** |
| Resolution | `schema_version` (`1.0`), `generation` (id, options, status, validity), `source` (name, file SHA-256, order-independent connectivity digest), `profile` (name, origin, digest). The contract is published as `docs/pinmap.schema.json` (JSON Schema 2020-12). Every generated file carries a provenance header with the same generation id. No absolute path is written. |
| Implementation | `provenance.py`, `emit_json.py`, `docs/pinmap.schema.json` |
| Evidence | `test_v060_outputs.py::TestSchemaFile`, `::TestPinmapJsonContract` (all 13 profiles, the committed examples, invalid artifacts; checked with the tests' validator and with `jsonschema`), `::TestProvenance`. |
| Remaining | The schema is `1.0` of a pre-1.0 tool; what is frozen at 1.0 is OD-08. |

### PMG-035 — Same pin listed twice in one net is reported as a conflict (P3)

| | |
|---|---|
| In scope | Yes (WP-0) |
| Status | **Resolved, verified** |
| Resolution | A repeated connection (also through an alias, `GP5` and `GPIO5`) is counted once and recorded (`I202`, ledger kind `duplicate`). |
| Implementation | `mcu_profiles.py` |
| Evidence | `test_v060_conservation_determinism.py::TestEveryConnectionIsAccountedFor`. Repro PMG-035: fails `--strict` → exit 0. |
| Remaining | None. |

### PMG-036 — sdist ships the tests without their fixtures (P3)

| | |
|---|---|
| In scope | Yes (WP-0) |
| Status | **Resolved, verified** |
| Resolution | `MANIFEST.in` lists everything the tests read. |
| Implementation | `MANIFEST.in`, `.github/workflows/build-test.yml` (job `sdist`) |
| Evidence | `test_v060_packaging.py::TestSdistManifest`; the full suite passes when run from an unpacked sdist (verification report, section 8). The first such run failed on one file the manifest had missed (R06-14), which is why the run from the sdist, and not the manifest test alone, is the evidence. |
| Remaining | None. |

### PMG-037 — Exit code 2 means both "bad command line" and "strict validation failed" (P3)

| | |
|---|---|
| In scope | Yes (WP-1) |
| Status | **Resolved, verified** |
| Resolution | 0 generated, 1 fatal, 2 command-line usage only, 3 validation failed. |
| Implementation | `cli.py`, `diagnostics.py` |
| Evidence | `test_v060_diagnostics.py::TestExitCodes`; CI step "Failure semantics" asserts the exact codes. |
| Remaining | None. Breaking change, documented in the migration guide. |

### PMG-038 — Quoted CSV field containing a newline is silently joined into one name (P3)

| | |
|---|---|
| In scope | Yes (WP-1) |
| Status | **Resolved, verified** |
| Resolution | A line break inside a net, pin or reference field is `E104`. |
| Implementation | `bom_csv.py` |
| Evidence | `test_v060_input_fidelity.py::TestCsvRecords`. Repro PMG-038. |
| Remaining | None. |

### PMG-039 — EAGLE XML internal entities are expanded without limit (P3)

| | |
|---|---|
| In scope | Yes (WP-2) |
| Status | **Resolved, verified** |
| Resolution | A schematic that declares any entity is refused before expansion (`F006`). External DTDs and entities are never fetched. Ordinary EAGLE files, including the standard `<!DOCTYPE eagle SYSTEM "eagle.dtd">`, still load. |
| Implementation | `eagle_sch.py` |
| Evidence | `test_v060_input_fidelity.py::TestEagleXml` (bounded expansion fixture, a larger generated one, an external-entity file, the bundled sample schematic). Repro PMG-039. |
| Remaining | None. |

### PMG-040 — Hierarchical designs are not supported and the message does not say so (P3)

| | |
|---|---|
| In scope | Yes (WP-2) |
| Status | **Resolved, verified** (the message; traversal is not in scope) |
| Resolution | An MCU inside a module is refused with an explicit message (`F007`). A design with modules whose MCU is on a top-level sheet is processed, with a notice (`N601`). |
| Implementation | `eagle_sch.py` |
| Evidence | `test_v060_input_fidelity.py::TestEagleXml`. Repro PMG-040. |
| Remaining | Traversing hierarchical designs is a 1.x feature. |

### PMG-043 — Repository hygiene for a 1.0 (P3)

| | |
|---|---|
| In scope | Yes (WP-0) |
| Status | **Partially resolved** |
| Resolution | Added `CHANGELOG.md` (with the tag-only `v0.5.1` recorded and left in place) and `SECURITY.md` (GitHub private vulnerability reporting; no e-mail address was invented). `.gitignore` covers the new working files. |
| Implementation | `CHANGELOG.md`, `SECURITY.md`, `.gitignore` |
| Evidence | `test_v060_packaging.py::TestRepositoryPolicyFiles`. |
| Remaining | **Owner actions** (repository settings, which this assignment may not change): enable private vulnerability reporting; protect `main`; decide what to do with tag `v0.5.1`. |

### PMG-046 — Deprecated `normalize.py` shim still shipped with a stale removal version (P4)

| | |
|---|---|
| In scope | Yes (WP-0, notice only) |
| Status | **Resolved, verified** |
| Resolution | The note now says the shim ships in 0.6.0 and will be removed before 1.0.0, no earlier than 0.8.0. The shim itself is unchanged. |
| Implementation | `tools/pinmapgen/normalize.py`, docs |
| Evidence | `test_v060_packaging.py::TestDocumentationMatchesTheCode`. |
| Remaining | Removing the shim (0.8.0 or later). |

### PMG-047 — Excel `sep=` preamble and non-UTF-8 encodings are rejected rather than handled (P4)

| | |
|---|---|
| In scope | Yes, as far as input reliability is concerned (WP-2) |
| Status | **Partially resolved** |
| Resolution | An Excel `sep=` first line is honoured. UTF-16 is accepted when the file has a byte-order mark. Semicolon and tab delimiters are detected from the header. Each non-default dialect is reported (`N101`). Input that cannot be decoded is refused with an explanation (`F002`). |
| Implementation | `bom_csv.py` |
| Evidence | `test_v060_input_fidelity.py::TestCsvHeaderAndDialect`; `test_v060_conservation_determinism.py::TestDialectDoesNotChangeTheMeaning`. Repro PMG-047a/b. |
| Remaining | Legacy 8-bit encodings (cp1252 and similar) are refused, not decoded: guessing an encoding was ruled out for this release. An explicit `--encoding` option would be a 1.x feature. |

### Remaining work for the findings above, by milestone

Findings in this section that are not listed here have no remaining work:
PMG-001, 007, 008, 020, 025, 030, 035, 036, 037, 038, 039.

| Finding | Remaining work | Assigned to |
|---------|----------------|-------------|
| PMG-002 | Confirm on a real Fusion export that the pin column holds names | 0.6.0 owner acceptance |
| PMG-029 | First real run of the release workflow | the 0.6.0 release itself |
| PMG-043 | Enable private vulnerability reporting; protect `main`; decide on tag `v0.5.1` | owner, before the 0.6.0 release |
| PMG-009 | Check the non-GPIO lists against vendor data and real symbols | 0.6.0 owner acceptance, then 0.7.0 |
| PMG-003 | Board-label aliases that assume one board (R06-11) | 0.7.0 (OD-04) |
| PMG-046 | Remove the `normalize.py` shim | 0.8.0 or later, before 1.0.0 |
| PMG-012 | Remove the legacy `validation_errors` / `validation_warnings` summaries | 1.0.0-rc (OD-08) |
| PMG-031 | Decide what of the schema is frozen | 1.0.0-rc (OD-08) |
| PMG-040 | Traverse hierarchical designs | 1.x |
| PMG-047 | An explicit `--encoding` option for legacy 8-bit files | 1.x |
| PMG-011 | Output transaction on network and cloud-synchronised folders | not scheduled; owner to decide whether it matters |

## 3. Findings partly in scope, and findings outside it

### 3.1 Partly in scope

| ID | Pri | Status | Done in 0.6.0 | Evidence | Remaining | Milestone |
|----|-----|--------|---------------|----------|-----------|-----------|
| PMG-006 | P1 | **Contained** | A pin with no Arduino pin number is an error (`E401`) before anything is written; `255` is never emitted. ATSAMD51, which has no pin table, therefore needs `--no-arduino`. (`emit_arduino.py`) | `test_v060_outputs.py::TestNoInventedPinValues`. Repro PMG-006. | A pin table for ATSAMD51; a table per board rather than per chip. | 0.7.0 |
| PMG-028 | P2 | **Partially resolved** | Canonical pin names of a profile must match `[A-Za-z][A-Za-z0-9_]*` (`profile_schema.py`), so a custom profile cannot put code into a generated file; `profiles check` rejects such a profile. All free text copied into comments and docstrings passes through `naming.comment_text`. | `test_v060_input_fidelity.py::TestProfilePinNameContainment`; `test_v060_outputs.py::TestHostileTextStaysInsideComments`. | The rest of the generated-code safety package (WP-4). | 0.7.0 |
| PMG-032 | P2 | **Partially resolved** | Tests execute the generated MicroPython module against a stand-in `machine` and parse the generated header, and compare both with `pinmap.json` (one RP2040 netlist; value checks for seven MCUs). `pinmap.json` is validated against the schema for all 13 profiles. CI gained exact exit-code checks, an sdist job that runs the suite from the unpacked sdist, and schema validation with `jsonschema`. | `test_v060_outputs.py::TestFirmwareAgreesWithThePinMap`; `.github/workflows/build-test.yml`. | CI jobs that compile the header with real Arduino cores and import the module in real MicroPython; tests of profile data against a source. Local AVR/ESP32 compiles are in the verification report, section 9. | 0.7.0 |
| PMG-033 | P2 | **Partially resolved, awaiting external verification** | The two generating ULPs decide their result dialog from the CLI's exit code and status line instead of searching the log for words; failed runs never show the success dialog or open the output folder; `PinmapGen.ulp` has a *Strict* checkbox; neither passes `--allow-errors`. | `test_v060_frontends.py::TestUlpSourcesStatic` — **checks of the source text only**. | **Not executed in Fusion** (Test F9). Fixed MCU list, custom profiles, hierarchy, clone-only setup, Windows-only: unchanged. | 0.8.0; Fusion verification before 1.0.0-rc |
| PMG-044 | P3 | **Partially resolved** | The watcher reports a failed regeneration as failed and prints its messages; forwards `--strict`, `--allow-numeric-pins`, `--ignore-pin`, `--no-*`, `--diagnostics-file`; cannot be given `--allow-errors`. | `test_v060_frontends.py::TestWatcher*` (real subprocess runs). | It still does not generate on start. | 0.8.0 |

### 3.2 Outside the 0.6.0 scope, with containment

| ID | Pri | Status | Containment in 0.6.0 | Evidence | Remaining | Milestone |
|----|-----|--------|----------------------|----------|-----------|-----------|
| PMG-004 | P0 | **Contained** | `ADC0`–`ADC7` are refused on RP2350 (`E205`) because they are different pins on the two packages; the profile no longer selects a package silently for them. | `test_v060_input_fidelity.py::TestRp2350Containment`. Repro PMG-004: exit 0 → exit 3. | **The profile still accepts `GP0`–`GP47` for both packages and does not know which is fitted; `GP30`–`GP47` do not exist on RP2350A.** Per-package profiles are needed. Stated in the README and the migration guide. | 0.7.0 |
| PMG-005 | P1 | **Contained (warning only)** | Every nRF52840 run that writes an Arduino header reports `W401` (blocks under `--strict`), and the header carries the note. The README now says the numbers are wrong on the Feather nRF52840. This is the first step the audit recommended for this finding. | `test_v060_outputs.py::TestNoInventedPinValues` (asserts `W401`). | The values are still raw Nordic numbers, which are wrong on cores with a variant table. A default run still exits 0 and writes the header. **A warning is weaker containment than an error; whether that is acceptable for 0.6.0 is an owner decision** (implementation report, section 10). | 0.7.0 |

### 3.3 Outside the 0.6.0 scope, unchanged

None of these was modified. Where 0.6.0 changes how the defect shows up, it
is noted.

| ID | Pri | Title (short) | Status | Note | Milestone |
|----|-----|---------------|--------|------|-----------|
| PMG-010 | P1 | Capability model cannot detect wrong-bus assignments | Unresolved | — | 0.7.0 |
| PMG-013 | P1 | `stm32g0` profile contradicts the chip | Unresolved | Removing the catch-all pattern did not correct profile data. | 0.7.0 |
| PMG-014 | P1 | `stm32f411` profile grants functions the chip lacks | Unresolved | — | 0.7.0 |
| PMG-015 | P1 | `stm32h743` profile errors | Unresolved | — | 0.7.0 |
| PMG-016 | P1 | Net names become unprefixed global macros | Unresolved | Reserved-word and collision renames are now reported (`N301`) and recorded in `identifiers`; the scheme itself is OD-06. | 0.7.0 |
| PMG-017 | P2 | Arduino bus helpers use the first controller | Unresolved | — | 0.7.0 |
| PMG-018 | P1 | Import package is named `tools` | Unresolved | Renaming was excluded from this release. | 0.8.0 |
| PMG-019 | P1 | No evidence the ULPs have been executed | Unresolved | Still true, and now also for the 0.6.0 ULP changes. | Before 1.0.0-rc |
| PMG-021 | P2 | Role inference by substring misclassifies names | Unresolved | — | 0.7.0 |
| PMG-022 | P2 | Two differential pairs of one kind do not compile | Unresolved | Not re-tested. | 0.7.0 |
| PMG-023 | P2 | `ADC_READ_VOLTAGE` assumes a reference voltage | Unresolved | — | 0.7.0 |
| PMG-024 | P2 | MicroPython helpers not valid on every port; module emitted for AVR | Unresolved | A MicroPython module for AVR now reports `W402`. | 0.7.0 |
| PMG-026 | P2 | ESP32 profiles omit flash/PSRAM, USB, ADC2 limits | Unresolved | A pin the ESP32 profile omits (for example flash pin `GPIO6`) now stops the run with `E201`; in 0.5.2 it was dropped and the run exited 0. | 0.7.0 |
| PMG-027 | P2 | SAMD profile errors | Unresolved | — | 0.7.0 |
| PMG-034 | P2 | Licence does not cover generated files | Unresolved | Owner decision OD-09; no licence text was changed. | 1.0.0 |
| PMG-041 | P3 | Minor profile data gaps (AVR, nRF52840) | Unresolved | — | 0.7.0 |
| PMG-042 | P3 | Non-ASCII net names collapse to generic identifiers | Unresolved | The original name is kept in `pins` and `identifiers`. | 1.x |
| PMG-045 | P4 | Mermaid node id collides with the hub for a net named `MCU` | Unresolved | — | 0.7.0 |

## 4. Defects found during the 0.6.0 work

These are not audit findings. Each was found while implementing or during
the final self-review, and each fixed item has a permanent test.

| ID | Found | Defect | Present in 0.5.2? | Status | Evidence |
|----|-------|--------|-------------------|--------|----------|
| R06-01 | Implementation | An invalid custom profile was reported as an internal error. | Yes | **Fixed** — `F009` with the reason. | `test_v060_input_fidelity.py::TestProfilePinNameContainment` |
| R06-02 | Implementation | Text from the schematic or command line (a multi-pin net name, the source file name, the MCU reference) could end the comment or docstring it was printed in inside generated code. An EAGLE character reference could carry a line break into a name. | Partly (file name, MCU reference) | **Fixed** — `naming.comment_text`; control characters in names are `E105`. | `test_v060_outputs.py::TestHostileTextStaysInsideComments` |
| R06-03 | Implementation | A failure while an emitter was writing its staged file was reported as an internal error. | New code | **Fixed** — `F012`. | `test_v060_transaction.py::TestPublicationIsAllOrNothing` |
| R06-04 | Implementation | After a failed rollback the console said "No output files were written", and the status line said `outputs=unchanged`. | New code | **Fixed** — "may be a MIX of two runs"; `outputs=inconsistent`. | `test_v060_transaction.py::TestRollbackFailureAndRecovery`; `test_v060_frontends.py::TestWatcherDescribeResultTable` |
| R06-05 | Self-review | A run that was **killed** while moving files into place left a mixed set with no warning in the output folder (only a hidden lock and working directory). | New code | **Fixed** — the warning file is written before the first file moves and removed after the last. | `test_v060_transaction.py::TestKilledRunLeavesAWarning` (real `os._exit`) |
| R06-06 | Self-review | After such a kill, a following run that failed validation did not restore the last complete set, and overwrote the warning with "these files are from an earlier run". | New code | **Fixed** — every run restores first (`recover_interrupted`). | same class, `test_process_killed_during_the_first_publication` |
| R06-07 | Self-review | An EAGLE pin reference of the MCU with no pin name, on a net with no name, or with no part name disappeared without a message. | Yes | **Fixed** — `E106`. | `test_v060_input_fidelity.py::TestEagleXml` |
| R06-08 | Self-review | `--log-file` or `--diagnostics-file` could name a generated file and replace it, leaving a set that looked complete. | Yes (`--log-file`) | **Fixed** — refused as a usage error before anything is opened. | `test_v060_transaction.py::TestReportPathsCannotClobberOutputs` |
| R06-09 | Self-review | The ULPs read the *first* `PINMAPGEN-STATUS:` text in the log; a net name echoed in a message could have been taken for the status line. | New code | **Changed** — the ULPs search from the end (`strrstr`). **Not executed in Fusion.** | `test_v060_frontends.py::TestUlpSourcesStatic` (static) |
| R06-10 | Implementation | Tests that ran the CLI in-process leaked a `--profile-dir` into later tests. | Test code | **Fixed** in the test helper. | full suite passes in one process |
| R06-11 | Self-review | Board-label aliases (`D13`, `A0` in `atmega328p`; `D5` in `atsamd21`) assume one board (Uno, Zero). On another board with the same chip they resolve to the wrong pin, without a warning. | Yes | **Open** — explicit, documented aliases, not guesses; needs the board-file decision OD-04. | — |
| R06-12 | Self-review | `pinmapgen-invalid/` from an `--allow-errors` run is not removed by a later successful run. | New code | **Open, by design** — PinmapGen never deletes a directory; the files cannot be built. Documented. | — |
| R06-13 | Verification | `ruff check tools tests` reports 97 findings against the project's configuration (16 at 0.5.2). | — | **Open** — style rules, none affecting behaviour; 35 are `EM101` on `raise collector.fatal("F0xx", ...)`, where the string is a diagnostic code, not a message. CI does not run `ruff`. | verification report, section 3 |
| R06-14 | Verification | The sdist did not contain `.gitignore`, which one packaging test reads, so the suite failed when run from an unpacked sdist (1 error of 666). The manifest test did not look at top-level files named by tests. | New in this branch | **Fixed** — `MANIFEST.in`; the manifest test now also checks every top-level file a test reads. | `test_v060_packaging.py::TestSdistManifest`; suite run from the sdist |
| R06-15 | Verification | No test would have noticed if the identifier module stopped sorting: for nets whose names collide (`SPI`, `SPI_PIN`, `SPI-PIN`), the `_2` / `_3` suffixes would then depend on the hash seed. The code was correct; the test was missing (found by a mutation check). | Test gap, also in 0.5.2 | **Fixed** — test added. | `test_v060_conservation_determinism.py::TestIdenticalInputGivesIdenticalBytes` |
| R06-16 | Self-review | The part at `--mcu-ref` is not checked against `--mcu`: the `Component` column is free text and is not compared. A profile of the wrong chip in the same family can give a run that succeeds. | Yes | **Open** — a notice when the component text names a different known MCU could be added with the 0.7.0 profile work. | verification report, section 7 |
| R06-17 | Verification | The console-encoding test ran four encodings (cp437, ASCII, cp1252, UTF-8), not the code pages the audit had named for PMG-025. | Test gap, new | **Fixed** — the test also runs cp850, cp932, cp936 and cp949. | `test_v060_diagnostics.py::TestConsoleEncoding` |

## 5. What "verified" does not cover

- No Fusion Electronics run: the ULP changes (PMG-033, R06-09) and the
  claim that Fusion exports pin names (PMG-002) are unverified.
- No real Fusion export: every fixture is synthetic or hand-written.
- No hardware and no MicroPython runtime. Generated Arduino headers were
  compiled only for AVR and ESP32 cores (verification report, section 9).
- Vendor data: the non-GPIO lists named under PMG-009.
- GitHub: the release workflow (PMG-029) and the extended CI jobs were
  checked locally but have not run on GitHub.
