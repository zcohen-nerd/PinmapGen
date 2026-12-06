# PinmapGen 0.6.0 — Implementation Report

Milestone: **Data Integrity and Reliability**, the first remediation
release after the independent audit of 0.5.2.

Companion documents in this folder:
[findings register](FINDINGS_DISPOSITION.md) ·
[verification report](VERIFICATION_REPORT.md) ·
[migration guide](MIGRATION_GUIDE.md) ·
[owner acceptance checklist](OWNER_ACCEPTANCE_CHECKLIST.md) ·
[release summary](RELEASE_SUMMARY.md)

## 1. Executive summary

The objective was: PinmapGen writes outputs that faithfully represent the
source schematic, or fails visibly when it cannot establish a trustworthy
mapping.

That is now the behaviour, as far as automated tests on one Windows
machine can show:

- A malformed row, an unknown pin name, a pad number, a pin on two nets
  or an output that cannot be represented **stops the run** (exit code 3)
  and nothing is written. In 0.5.2 each of these exited 0 and wrote
  firmware files.
- The tool no longer guesses: no catch-all pin-name repair, no reading of
  bare numbers as GPIO numbers, no encoding guessing, no placeholder pin
  value.
- Output is deterministic, and is published as a set or not at all.
- `pinmap.json` has a versioned, published schema and records where the
  data came from.

Of the 47 audit findings, 18 are resolved and verified, 2 are resolved
but need a check that could not be done here, 6 are partly resolved, 3
are contained, and 18 were outside this release and are unchanged. The
test suite grew from 392 to 668 tests and passes on Python 3.11–3.14.

**What is not established:** the Fusion ULP changes have never run in
Fusion; no real Fusion export, no hardware, no macOS or Linux run, and no
run of the changed GitHub workflows. The release should not be tagged
before the owner's checklist is done (section 11).

Nothing was pushed, merged, tagged or released.

## 2. Commits

- **Starting commit:** `fceeb6c` on `main` (PinmapGen 0.5.2).
- **Branch:** `sprint/0.6.0-data-integrity`, local only.
- **Final commit:** the head of that branch. It is the commit that adds
  this report, so its hash cannot be printed here;
  `git log -1 sprint/0.6.0-data-integrity` shows it.

| Commit | Work package | Contents |
|--------|--------------|----------|
| `781f761` | WP-0 | sdist manifest; `.gitignore` for the generator's working files |
| `093e5cc` | WP-1, WP-2, WP-3 | diagnostics core, input fidelity, deterministic transactional output, JSON contract; profiles; tests |
| `7c6c0be` | limited front-end changes | watcher and Fusion ULPs act on the CLI result |
| `c80a10b` | WP-0, WP-6 (part) | release workflow hardening; CI exit-code checks and sdist job |
| `7f7b121` | WP-0 | documentation, changelog, security policy, diagnostics reference, packaging tests |
| `5240973` | — | examples regenerated with 0.6.0 |
| `44fd0b1` | WP-0 | contributing guide: changelog step of a release |
| `d3f26e1` | WP-6 (part) | console-encoding test extended to the code pages named in PMG-025 |
| head | — | this folder |

The test suite was run on the final tree. The intermediate commits are a
split for review; **they were not tested one by one**, and some of them
are known not to pass on their own (for example `093e5cc` contains tests
that read the examples regenerated in `5240973`).

## 3. Work packages completed

| Package | Status | Summary |
|---------|--------|---------|
| WP-0 Documentation truth and zero-risk fixes | Complete | Documentation corrected against the code; `CHANGELOG.md`, `SECURITY.md`, `MANIFEST.in`; console encoding crash; release workflow input handling; duplicate-connection false conflict; shim removal note |
| WP-1 Diagnostics core and failure semantics | Complete | One diagnostic model; 52 codes; exit codes 0/1/2/3; errors block by default; `--strict`; `--allow-errors`; status line; report file |
| WP-2 Input fidelity | Complete | CSV record checks; pad column separated; numeric pins need opt-in; catch-all removed; non-GPIO pins; EAGLE entity refusal, hierarchy and incomplete references; decorated pin names |
| WP-3 Deterministic, transactional output and JSON contract | Complete | Canonical ordering; indexed constants for multi-pin nets; staged, verified, locked publication with rollback and recovery; manifest; schema; provenance |
| WP-6 Verification infrastructure (the parts needed here) | Partial, as scoped | 264 new tests; CI exit-code checks; sdist job; schema validation in CI. Real-core compile jobs and profile-data tests are 0.7.0 |
| ULP, watcher, emitters (where directly required) | Done, ULP unverified | See the findings register, PMG-033 and PMG-044 |

## 4. Architectural changes

The modular pipeline is unchanged in shape:
**parser → profile → emitters**. Four modules were added and the stages
now pass typed records instead of printing and returning loose
dictionaries. The runtime still uses the standard library only.

```
CSV / EAGLE parser ──► Connection records ──► MCU profile ──► canonical pin map
        │                                         │                  │
        └────────── DiagnosticCollector ◄─────────┴──────────────────┤
                              │                                      ▼
                 exit code, console, status line,        identifiers, preflight,
                 log, report file, pinmap.json           provenance
                                                                     │
                                                                     ▼
                                              OutputTransaction: stage ► verify ► publish
```

| New module | Purpose |
|------------|---------|
| `tools/pinmapgen/diagnostics.py` | `Diagnostic`, `Severity`, the code table, `DiagnosticCollector`, exit-code policy, rendering |
| `tools/pinmapgen/connections.py` | `Connection`: one MCU connection as read (net, pin name, pad, source line) |
| `tools/pinmapgen/provenance.py` | generation id, file and connectivity digests, profile digest, header lines |
| `tools/pinmapgen/transaction.py` | lock, staging, verification, publication, rollback, journal recovery, manifest, stale files, failure marker |

Changed responsibilities:

- **Parsers** (`bom_csv.py`, `eagle_sch.py`) return every connection of
  the selected part and report every problem; they no longer skip rows.
  The old dictionary-returning functions remain as wrappers.
- **Profiles** (`mcu_profiles.py`, `profile_loader.py`,
  `profile_schema.py`) resolve a pin name to exactly one of: a GPIO, a
  declared non-GPIO pin, an explicitly ignored pin, or an error. Every
  connection gets a ledger entry in `pinmap.json` (`connections`).
- **Emitters** write only to the path they are given and take identifiers
  from one shared map (`naming.py`), so every file uses the same constant
  for the same net.
- **CLI** (`cli.py`) owns the run: collects, decides, publishes through
  the transaction, prints the status line.
- **Front ends** (watcher, ULPs) read the exit code and the status line.

## 5. Files changed

`fceeb6c` to the last code commit: 100 files, about 11,500 lines added
and 1,200 removed. Roughly:

| Area | Files | Notes |
|------|-------|-------|
| `tools/pinmapgen/*.py` | 19 (4 new) | +3,758 / −708 |
| `tools/pinmapgen/profiles/` | 14 | all 13 profiles and their README |
| `tests/` | 24 (8 new, plus 5 fixture files) | +4,946 / −90 |
| `fusion_addin/` | 4 | three ULPs and the ULP guide |
| `.github/workflows/` | 3 | `docs.yml` unchanged |
| `examples/` | 18 | regenerated; 3 new manifests |
| documentation | 15 | plus this folder |

Not touched: `LICENSE`, `hardware/`, `.vscode/`, `.githooks/`, the issue
templates, `dependabot.yml`, and the audit package (which is outside the
repository).

## 6. Important decisions

1. **Errors block; warnings do not, unless `--strict`.** Owner decision
   OD-01, option A, as the assignment specified.
2. **A bare number is an error, with an explicit opt-in.** OD-03,
   option A.
3. **`--allow-errors` is a debugging aid, not the old behaviour.** It
   writes to `<out-root>/pinmapgen-invalid/`, every file is labelled
   INVALID and cannot be built or imported, and the exit code stays 3.
   The published output is never touched.
4. **Non-GPIO pins are declared per profile** rather than matched by
   broad patterns. A name that is not declared is an error, so a mistake
   in a list produces a visible failure instead of a silent drop.
5. **A net on several pins is a warning with indexed constants**, not an
   error: shared nets are legitimate, every pin is kept, and `--strict`
   still blocks it.
6. **Encodings are never guessed.** UTF-8 (with or without BOM) and
   UTF-16 with BOM are read; anything else is refused with an
   explanation.
7. **The transaction never deletes a directory and never removes a file
   it cannot prove it wrote.** Stale files are removed only when the
   manifest lists them and their content is unchanged.
8. **Containment of out-of-scope hardware findings** by refusing the
   known-wrong case: RP2350 `ADC0`–`ADC7` (PMG-004), pins without an
   Arduino number (PMG-006). nRF52840 Arduino numbering (PMG-005) is
   contained by a warning — see section 10.
9. **The JSON schema version is the string `"1.0"`**, so a later minor
   revision can be expressed.
10. **Existing tests were migrated, not deleted**, where they asserted
    behaviour this release removes (verification report, section 4).

## 7. Breaking changes

Described for users in the [migration guide](MIGRATION_GUIDE.md).

- Exit codes: validation failure is `3` (was `2`, and only under
  `--strict`); `2` is command-line usage only; an unknown `--mcu` is `1`.
- A run with errors writes nothing (it used to write files and exit 0).
- `--strict` also fails on warnings.
- Refused inputs: bare numeric pins; names the profile does not define
  (including Arduino-style labels on seven profiles); `ADC0`–`ADC7` on
  RP2350; malformed CSV rows; EAGLE files that declare entities; a CSV
  with a pad column and no pin-name column.
- A net on several pins yields `NET_1`, `NET_2`; the bare `NET` constant
  is gone.
- Arduino output for ATSAMD51 needs `--no-arduino`.
- Console message format; scripts should use the exit code or the status
  line.
- New files next to the outputs (manifest, failure marker, lock, working
  directory).
- Python API: `normalize_pin_name` no longer accepts bare numbers without
  `allow_numeric=True`; `create_canonical_pinmap` returns additional
  keys.
- Custom profiles: canonical pin names must be identifiers; a catch-all
  pattern is still accepted by the schema (see section 8).

## 8. Deviations from the audit's recommendations

| Finding | Audit recommended | Implemented | Reason |
|---------|-------------------|-------------|--------|
| PMG-008 | `--allow-errors` "for the old behaviour" | Separate directory, INVALID labels, exit 3 | The assignment requires that the override cannot silently publish invalid firmware |
| PMG-007 | Error for a multi-pin net unless a recognised shared case | Warning (`W305`) with indexed constants | No reliable way to recognise "shared" from a netlist; nothing is lost and `--strict` blocks it |
| PMG-006 | `#error`-guarded sentinel plus warning; complete the Zero table; SAMD51 table | Error (`E401`) before anything is written | Simpler and safer; the tables are profile work for 0.7.0 |
| PMG-003 | Also a profile lint against over-broad patterns | Not implemented | The patterns were removed from the built-in profiles; a lint for custom profiles belongs with the 0.7.0 profile work |
| PMG-009 | Decorated-name patterns; collect real names from the owner's libraries | Compound names are split and must name exactly one pin; real names not collected | Splitting avoids new patterns; real symbols need the owner (checklist B) |
| PMG-011 | Temporary directory and `os.replace` | Also lock, journal, manifest, verification, failure marker | Needed for "no apparently successful mixed set" after a crash |
| PMG-031 | `schema_version: 1` | `"1.0"` | Decision 9 |
| PMG-033 | Profile list from the CLI, argument quoting, PATH lookup | Result handling and *Strict* checkbox only | Only what a truthful result needs; the rest is 0.8.0 |
| PMG-044 | Generate once at start; forward unknown options | Forwards a fixed list; no generation at start | Kept the change small; 0.8.0 |
| PMG-047 | Try cp1252 with a notice | Refused | The assignment rules out encoding guessing |

**Deviation from the assignment's delivery format.** WP-1, WP-2 and WP-3
are one commit (`093e5cc`), not three. They rewrite the same functions
(`create_canonical_pinmap`, the CLI run, both parsers), and separate
commits would have had to be reconstructed states that never existed and
were never tested.

## 9. Remaining limitations and known risks

**Limitations**

- RP2350: the profile still accepts `GP0`–`GP47` without knowing the
  package; `GP30`–`GP47` do not exist on RP2350A (PMG-004, 0.7.0).
- nRF52840 Arduino numbers are wrong on boards with a variant table; a
  warning is the only guard (PMG-005, 0.7.0).
- Profile data errors found by the audit in the STM32, SAMD, ESP32 and
  AVR profiles are unchanged (PMG-013, 014, 015, 026, 027, 041).
- Board-label aliases (`D13`, `A0` on `atmega328p`; `D5` on `atsamd21`)
  assume the Uno and the Zero (R06-11).
- The part at `--mcu-ref` is not checked against `--mcu`; the wrong
  profile of the same chip family is not detected (R06-16).
- Net names still become unprefixed global macros (PMG-016).
- Legacy 8-bit CSV encodings are refused.
- Hierarchical EAGLE designs are detected, not traversed.
- `pinmapgen-invalid/` is not removed by a later successful run.
- The watcher does not generate on start.

**Risks**

1. **The ULP changes may not even load in Fusion.** They were written
   without a ULP compiler; a syntax error would stop the ULP from
   running at all. Highest-priority manual check.
2. **Designs that worked in 0.5.2 will now fail**, by intent. The likely
   friction is a real MCU symbol whose supply or special pins are not in
   a profile's non-GPIO list: the run stops with `E201`. The workaround
   is `--ignore-pin NAME`; the fix is to add the name to the profile.
3. **Three non-GPIO lists and the Pico board names were written from
   memory**, not from a vendor file (PMG-009).
4. **Only Windows was tested.** File locking, case-insensitive paths and
   atomic replacement differ on other systems; the code has branches for
   them that have not run.
5. **Cloud-synchronised and network folders** were not tested with the
   output transaction.
6. **The changed workflows have not run on GitHub.**
7. **One large commit** for WP-1 to WP-3 is hard to review and to
   bisect.
8. **Lint findings rose from 16 to 97** (style only; R06-13).

## 10. Owner decisions still required

| # | Decision | Why now | Recommendation |
|---|----------|---------|----------------|
| 1 | **PMG-005: is a warning enough for nRF52840 Arduino output in 0.6.0?** A default run still exits 0 and writes a header whose numbers are wrong on the Feather nRF52840. `--strict` blocks it; the console, the header and the README say so. | It is the one known-wrong mapping that this release flags but does not refuse. | Accept the warning for 0.6.0 (it is the audit's recommended first step), or ask for it to become an error until board files exist. Either is a one-line change. |
| 2 | **Enable GitHub private vulnerability reporting** before `SECURITY.md` is published | `SECURITY.md` sends reporters there; no address was invented. If it is not enabled, the file points nowhere. | Enable it, or replace the instruction with a contact of your choice. |
| 3 | Confirm that `--allow-errors` should *not* restore the 0.5.2 behaviour | Deviation from the wording of OD-01 | Keep as implemented |
| 4 | Confirm multi-pin nets as a warning rather than an error | Deviation from the audit | Keep as implemented |
| 5 | Lint: clean up the 97 findings, or adjust the `ruff` rules | Not required for correctness; the count will otherwise keep growing | Exempt `EM101` for `collector.fatal`, fix the rest in 0.7.0 |
| 6 | Tag `v0.5.1`, which has no release | Documented in the changelog and left in place, as instructed | Leave it |
| 7 | Branch protection for `main` | Repository setting; not changed here | Require the CI checks |
| 8 | OD-04 (board files), OD-05 (verified targets and names), OD-06 (identifier scheme) | 0.7.0 cannot start without them | Decide before 0.7.0 planning |

## 11. Recommended next steps

1. Work through the [owner acceptance checklist](OWNER_ACCEPTANCE_CHECKLIST.md).
   Sections B (a real Fusion schematic) and F (the ULPs in Fusion) carry
   the most risk.
2. Decide item 1 of section 10.
3. Push the branch and open a pull request, so that the workflows run on
   Linux, macOS and Windows for the first time. Expect to fix something:
   they have only been checked on paper.
4. When CI is green and the checklist is signed: replace `Unreleased`
   with the date in `CHANGELOG.md`, merge, and tag `v0.6.0`. The release
   workflow publishes on the tag.
5. Keep the files from checklist section G (a real Fusion export, a real
   schematic) as fixtures; they replace the synthetic ones as the first
   task of 0.7.0.
6. Do not start 0.7.0 implementation before decisions OD-04 to OD-06.

**Release readiness.** The implementation is complete for the authorised
scope and passes its automated verification. It is **not yet ready to
tag**: steps 1 to 3 are open, and step 1 includes the only checks of the
Fusion integration that exist.
