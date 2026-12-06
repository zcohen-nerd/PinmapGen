# PinmapGen 0.6.0 — Release Summary for the Owner

**Status: corrected candidate, automatically verified on Windows, Linux
and macOS. Awaiting your Fusion and hardware acceptance tests. Not
accepted, not merged, not tagged, not released.**

0.6.0 makes PinmapGen either write a pin map that matches the schematic
export, or stop with an error and write nothing. In 0.5.2 a damaged CSV
row, a pad number in the pin column, an Arduino-style pin label or a pin
on two nets all produced firmware files and exit code 0. Each of those
now stops the run.

This page was first written for the implementation candidate (`9485cac`)
and has been rewritten after the corrective pass. The last section says
what changed between the two.

## Where things stand

| Stage | State |
|-------|-------|
| Implementation | Complete for the authorised scope |
| Automated verification | Complete: 742 tests pass on Windows, Linux and macOS, Python 3.11 to 3.14 |
| External verification: Fusion, a real export, hardware | **Not started.** Only you can do it. |
| Owner acceptance | **Not given** |
| Authorisation to merge, tag or release | **Not given.** You authorised pushing the branch and a draft pull request, for verification only. |

## Findings

| Outcome | Count | Findings |
|---------|-------|----------|
| Resolved and verified by automated test | 18 | PMG-001, 002, 003, 007, 008, 011, 012, 020, 025, 030, 031, 035, 036, 037, 038, 039, 040, 046 |
| Resolved, one external check outstanding | 2 | PMG-009 (pin lists now checked against vendor datasheets; not yet against a real library symbol), PMG-029 (release workflow not executed) |
| Partly resolved; remainder scheduled | 6 | PMG-028, 032, 033, 043, 044, 047 |
| Contained: the wrong result is refused, not fixed | 3 | PMG-004, 005, 006 |
| Not in this release, unchanged | 18 | PMG-010, 013–019, 021–024, 026, 027, 034, 041, 042, 045 |

All four P0 findings are resolved (001, 002, 003) or contained (004).
Every containment is now a refusal: nothing that is known to be wrong is
written with only a warning.

Twenty-three further defects and test gaps were found during the work
(R06-01 to R06-23). Twenty are fixed and tested. One is a change in a
ULP and therefore untested. One is kept by design, with its policy
written down (`pinmapgen-invalid/` is never deleted by the tool). One is
94 style findings from the linter, classified, none affecting behaviour,
cleanup deferred as you decided.
Details: [FINDINGS_DISPOSITION.md](FINDINGS_DISPOSITION.md).

## Automated verification

| | 0.5.2 (`fceeb6c`) | First candidate (`9485cac`) | Corrected candidate (`79b20d1`) |
|---|---|---|---|
| Tests | 392, all passing | 668, all passing | **742, all passing** |
| Python versions | 3.11 | 3.11 to 3.14 | 3.11 to 3.14 |
| Operating systems | Windows | Windows | **Windows, Linux, macOS** (GitHub CI) |
| Audit reproductions with the wrong outcome | 17 of 17 | 0 of 18 | 0 of 18 |

The two reproduction totals differ because one of the 18 cases uses an
option that 0.5.2 does not have. The step from 392 to 668 tests is 264
tests in new files plus 12 added to existing files. Both are laid out
case by case in [VERIFICATION_REPORT.md](VERIFICATION_REPORT.md),
sections 14 and 15.

Also verified: the suite passes from the built source package; the wheel
installs into an empty environment; the committed examples regenerate
byte for byte, on Windows and on Linux; generated Arduino headers compile
for Uno, Mega, ESP32, ESP32-S3 and ESP32-C3 with the constants at the
expected values; a header from a failed run does not compile.

CI on the draft pull request, commit `79b20d1`: all three workflows
succeeded, including all twelve operating-system and Python combinations.
The run addresses are in the verification report, section 20.

Acceptance criteria:

- Corrective pass, CP06-01 to CP06-20: **all 20 pass.**
- Release, RC06-01 to RC06-30: **28 pass; 2 pass in part with the rest
  blocked; none fail.** The two are the ULPs' use of the run status
  (RC06-12; needs Fusion) and the release workflow (RC06-24; checked
  statically, since running it would publish a release).

## Owner acceptance — not done, and not something I can do

1. **Run the ULPs in Fusion Electronics.** Their result dialogs were
   rewritten in 0.6.0 and have never been executed. They were written
   without a ULP compiler and may not load.
2. **Run a real Fusion export of one of your boards through the CLI.**
   Every test input is synthetic. This also shows what Fusion writes for
   the part name, which the new profile check reads.
3. **Flash a generated pin map and toggle pins** on a board you have.

The steps, with expected results and what to keep as evidence, are in
[OWNER_ACCEPTANCE_CHECKLIST.md](OWNER_ACCEPTANCE_CHECKLIST.md) (about two
hours with one board).

## Decisions

Decided by you and now implemented: nRF52840 Arduino output is refused;
ambiguous board labels are refused; a profile that contradicts the part
in the schematic is an error; `--ignore-pin` is kept with safeguards;
`pinmapgen-invalid/` is kept and clearly marked; indexed constants for
multi-pin nets; unsupported CSV encodings are refused; private
vulnerability reporting is enabled on GitHub; broad lint cleanup is
deferred.

Still open:

1. **Accept 0.6.0**, after the checklist.
2. Should a profile mismatch (`E303`) have an override option? I
   recommend not, unless a real export turns out to be refused wrongly.
3. Branch protection for `main`, and what to do with the tag `v0.5.1`.
4. Before 0.7.0: where board facts live (OD-04), which targets count as
   verified (OD-05), the identifier scheme (OD-06).
5. Before 0.8.0: what the Fusion App Store requires of a submission.
   Nothing about that has been established yet
   ([roadmap](../../ROADMAP.md)).

## What changes for users

Exit codes, several inputs that are now refused, no Arduino header for
nRF52840, and the constants for a net on more than one pin. Anyone with a
CI job or script around PinmapGen should read
[MIGRATION_GUIDE.md](MIGRATION_GUIDE.md) first.

## Known limits of this candidate

- The ULPs are unverified in Fusion (above).
- No Arduino header for nRF52840 and ATSAMD51; AVR and SAMD21 headers
  are for the Uno, Mega 2560 and Zero, and say so.
- Board labels such as `D13` are refused even when the board is obvious.
- The profile check confirms the part number, not the package, and can
  check nothing when the export does not name the part.
- The nRF52840 pin list was checked against an older copy of Nordic's
  specification from a mirror; Nordic's site refused automated access.
- The pin capability data of several profiles is as the audit found it
  (wrong or missing warnings about what a pin can do); that is 0.7.0.

## Branch, commit and pull request

- Branch `sprint/0.6.0-data-integrity`, pushed to GitHub, on top of
  `fceeb6c`. The nine commits of the first candidate are unchanged.
- Verified commit: `79b20d1f90d11beb0b0a553447c50a51526cde48`. The
  commits after it change only this folder and the manual Fusion test
  guide; the head of the branch is
  shown on the pull request.
- Draft pull request: https://github.com/zcohen-nerd/PinmapGen/pull/66

## Recommendation

- **Accepting 0.6.0:** not yet. The automated evidence is as complete as
  it can be made without Fusion and a board; the three acceptance steps
  are what is missing, and the first of them may still find that the
  ULPs do not load.
- **Merging, tagging, releasing:** only after you accept.
- **Starting 0.7.0:** planning can begin. Implementation should wait for
  0.6.0 acceptance and for OD-04, OD-05 and OD-06.

## What changed since the first version of this summary

| | First candidate | Now |
|---|---|---|
| nRF52840 Arduino header | written, with a warning | refused |
| Board labels (`D13`, `A0`, `LED1`) | mapped as on one board | refused, with the pin named |
| Part in the schematic against `--mcu` | not compared | compared; a contradiction is an error |
| `--ignore-pin` | could hide a GPIO | cannot |
| Non-GPIO pin lists | three unverified | all 13 checked against datasheets |
| Tests | 668 | 742 |
| Platforms | Windows | Windows, Linux, macOS |
| Branch | local only | pushed; draft pull request |
| Private vulnerability reporting | your action | enabled |

Full account: [IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md),
section 12.
