# PinmapGen 0.6.0 — Release Summary for the Owner

**Status: implementation complete and automatically verified. Not yet
accepted, not pushed, not tagged, not released.**

0.6.0 makes PinmapGen either write a pin map that matches the schematic
export, or stop with an error and write nothing. In 0.5.2 a damaged CSV
row, a pad number in the pin column, an Arduino-style pin label or a pin
on two nets all produced firmware files and exit code 0. Each of those
now stops the run.

## Findings

| Outcome | Count | Findings |
|---------|-------|----------|
| Resolved and verified by automated test | 18 | PMG-001, 002, 003, 007, 008, 011, 012, 020, 025, 030, 031, 035, 036, 037, 038, 039, 040, 046 |
| Resolved, one external check outstanding | 2 | PMG-009 (non-GPIO pin lists not checked against vendor data), PMG-029 (release workflow not executed) |
| Partly resolved; remainder scheduled | 6 | PMG-028, 032, 033, 043, 044, 047 |
| Contained: the wrong result is refused or flagged, not fixed | 3 | PMG-004, 005, 006 |
| Not in this release, unchanged | 18 | PMG-010, 013–019, 021–024, 026, 027, 034, 041, 042, 045 |

All four P0 findings are resolved (001, 002, 003) or contained (004).
Seventeen further defects and test gaps were found during the work:
twelve are fixed and tested, one is changed in a ULP and therefore
untested, and four are recorded as open. Details:
[FINDINGS_DISPOSITION.md](FINDINGS_DISPOSITION.md).

## Automated verification

| | 0.5.2 (`fceeb6c`) | 0.6.0 candidate |
|---|---|---|
| Tests | 392, all passing | **668, all passing** |
| Python versions run | 3.11 | 3.11, 3.12, 3.13, 3.14 |
| Operating system | Windows | Windows only |
| Audit reproductions with the wrong outcome | 17 of 17: 12 reported success wrongly, 4 failed wrongly, 1 failed without saying why | 0 of 18 |

Also done: the suite passes when run from the built source package; the
wheel installs into an empty environment and reports 0.6.0; generated
Arduino headers compile for Uno, Mega, ESP32, ESP32-S3 and ESP32-C3 with
the constants at the expected values; a header from a failed run refuses
to compile.

Acceptance criteria RC06-01 to RC06-30: **28 pass, 2 pass in part with
the rest blocked, none fail.** The two are the Fusion ULPs' use of the
run status (RC06-12; needs Fusion) and the release workflow (RC06-24;
checked statically, since executing it would publish a release). One
passing criterion carries a decision for you (RC06-28, below).
Details: [VERIFICATION_REPORT.md](VERIFICATION_REPORT.md), section 10.

## Owner acceptance — not done, and not something I can do

1. **Run the two generating ULPs in Fusion Electronics.** Their result
   dialogs were rewritten and have never been executed, in any version.
   They were written without a ULP compiler and may not load.
2. **Run a real Fusion export of one of your boards through the CLI.**
   Every test input is synthetic.
3. **Flash a generated pin map and toggle a pin** on a board you have.
4. **Push the branch and let CI run** on Linux, macOS and Windows. The
   workflows were changed and checked only on paper.

The steps, with expected results, are in
[OWNER_ACCEPTANCE_CHECKLIST.md](OWNER_ACCEPTANCE_CHECKLIST.md) (about 75
minutes).

## Decisions needed from you

1. **nRF52840 Arduino output.** The pin numbers are wrong on the Feather
   nRF52840. 0.6.0 warns on every run and blocks under `--strict`, but a
   default run still writes the header. Accept that for 0.6.0, or have it
   made an error. I recommend accepting it; it is the audit's own first
   step for this finding.
2. **Enable GitHub private vulnerability reporting** before the new
   `SECURITY.md` goes public, or give a contact to put in it.

Six smaller confirmations are in
[IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md), section 10.

## What changes for users

Exit codes, several inputs that are now refused, and the constants for a
net on more than one pin. Anyone with a CI job or script around PinmapGen
should read [MIGRATION_GUIDE.md](MIGRATION_GUIDE.md) first.

## Branch and commit

Branch `sprint/0.6.0-data-integrity`, local only, on top of `fceeb6c`.
The final commit is the head of the branch
(`git log -1 sprint/0.6.0-data-integrity`); the hand-off message names
its hash.

## Recommendation

- **Tagging 0.6.0:** not yet. Do the four acceptance steps and decision 1
  first.
- **Starting 0.7.0:** planning can begin now. Implementation should wait
  for 0.6.0 acceptance and for the three decisions 0.7.0 depends on:
  where board facts live (OD-04), which targets are "verified" (OD-05)
  and the identifier scheme (OD-06).
