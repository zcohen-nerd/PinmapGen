"""Front ends must report a run exactly as the CLI decided it (0.6.0).

Two front ends call the CLI for the user: the file watcher and the Fusion
ULPs. Neither may describe a failed or blocked run as generated
(PMG-006, PMG-044 in part, RC06 integration criteria).

- The watcher is Python and is exercised for real: its result reporting is
  driven by genuine CLI runs, and its regeneration callback is run end to
  end against real files.
- The ULPs are EAGLE User Language programs that only run inside Fusion
  Electronics. The checks in ``TestUlpSourcesStatic`` read the ULP *source
  text*. They are static checks, NOT an execution of the ULP: they show
  that the reviewed decision logic is still present, not that Fusion runs
  it correctly. See docs/FUSION_TEST_GUIDE.md, Test F9, for the manual
  test that has to be run in Fusion.
"""

from __future__ import annotations

import contextlib
import io
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests.v060_support import (
    MARKER,
    OUTPUT_FILES,
    REPO_ROOT,
    TempDirTestCase,
    tree_digest,
)
from tools.pinmapgen import watch

CLEAN = "LED,GP5,RP2040,U1\nBTN,GP6,RP2040,U1\n"
WITH_WARNING = "EN,GP5,RP2040,U1\nEN,GP6,RP2040,U1\n"  # W305: net on 2 pins
WITH_ERROR = "LED,GP5,RP2040,U1\nBAD,ZZ9,RP2040,U1\n"  # E201: unknown pin


class TestStatusLineParsing(unittest.TestCase):
    def test_fields_are_read_from_the_status_line(self):
        out = (
            "some text\n"
            "PINMAPGEN-STATUS: result=validation-failed exit=3 fatal=0 "
            "errors=2 warnings=1 notices=0 outputs=unchanged\n"
        )
        self.assertEqual(
            watch.parse_status_line(out),
            {"result": "validation-failed", "exit": "3", "fatal": "0",
             "errors": "2", "warnings": "1", "notices": "0",
             "outputs": "unchanged"},
        )

    def test_missing_status_line_is_an_empty_result(self):
        self.assertEqual(watch.parse_status_line("no status here\n"), {})
        self.assertEqual(watch.parse_status_line(""), {})

    def test_only_a_line_that_starts_with_the_prefix_counts(self):
        # Text echoed inside another message is not the status line.
        out = (
            "WARNING [W305] net 'PINMAPGEN-STATUS: result=ok warnings=0'\n"
            "PINMAPGEN-STATUS: result=ok-with-warnings exit=0 fatal=0 "
            "errors=0 warnings=1 notices=0 outputs=published\n"
        )
        status = watch.parse_status_line(out)
        self.assertEqual(status["result"], "ok-with-warnings")
        self.assertEqual(status["warnings"], "1")

    def test_the_last_status_line_wins(self):
        out = (
            "PINMAPGEN-STATUS: result=ok exit=0 warnings=0\n"
            "PINMAPGEN-STATUS: result=fatal exit=1 fatal=1\n"
        )
        self.assertEqual(watch.parse_status_line(out)["result"], "fatal")

    def test_windows_line_endings(self):
        out = "x\r\nPINMAPGEN-STATUS: result=ok exit=0 outputs=published\r\n"
        self.assertEqual(
            watch.parse_status_line(out)["outputs"], "published",
        )


class TestWatcherDescribesRealRuns(TempDirTestCase):
    """describe_result() fed with what the CLI really printed."""

    def describe(self, body: str, *extra: str) -> tuple[bool, str, object]:
        result = self.generate(self.csv(body), *extra)
        updated, headline = watch.describe_result(result.code, result.stdout)
        return updated, headline, result

    def test_clean_run(self):
        updated, headline, result = self.describe(CLEAN)
        self.assertEqual(result.code, 0)
        self.assertTrue(updated)
        self.assertEqual(headline, "Generated OK")

    def test_run_with_warnings_says_so(self):
        updated, headline, result = self.describe(WITH_WARNING)
        self.assertEqual(result.code, 0)
        self.assertIn("W305", result.codes())
        self.assertTrue(updated)
        self.assertIn("WITH WARNINGS", headline)
        self.assertIn("1 warning(s)", headline)
        self.assertNotIn("Generated OK", headline)

    def test_validation_failure_is_not_reported_as_generated(self):
        updated, headline, result = self.describe(WITH_ERROR)
        self.assertEqual(result.code, 3)
        self.assertFalse(updated)
        self.assertIn("VALIDATION FAILED", headline)
        self.assertIn("1 error(s)", headline)
        self.assertIn("NOT updated", headline)
        self.assertNotIn("Generated", headline)

    def test_strict_warning_is_a_validation_failure(self):
        updated, headline, result = self.describe(WITH_WARNING, "--strict")
        self.assertEqual(result.code, 3)
        self.assertFalse(updated)
        self.assertIn("VALIDATION FAILED", headline)
        self.assertIn("1 warning(s)", headline)

    def test_fatal_error_is_not_reported_as_generated(self):
        source = self.write("netlist.csv", "Foo,Bar\n1,2\n")
        result = self.generate(source)
        updated, headline = watch.describe_result(result.code, result.stdout)
        self.assertEqual(result.code, 1)
        self.assertFalse(updated)
        self.assertIn("FAILED", headline)
        self.assertIn("exit 1", headline)
        self.assertIn("NOT updated", headline)
        self.assertNotIn("Generated", headline)

    def test_usage_error(self):
        updated, headline = watch.describe_result(2, "usage: pinmapgen\n")
        self.assertFalse(updated)
        self.assertIn("invalid PinmapGen command line", headline)


class TestWatcherDescribeResultTable(unittest.TestCase):
    """The exit code decides; the status line never overrides it."""

    @staticmethod
    def line(**fields: object) -> str:
        return "PINMAPGEN-STATUS: " + " ".join(
            f"{k}={v}" for k, v in fields.items()
        ) + "\n"

    def test_nonzero_exit_is_never_success_whatever_the_status_says(self):
        lying = self.line(result="ok", exit=0, fatal=0, errors=0,
                          warnings=0, notices=0, outputs="published")
        for code in (1, 2, 3, 4, 127, -1, -9):
            with self.subTest(code=code):
                updated, headline = watch.describe_result(code, lying)
                self.assertFalse(updated)
                self.assertNotIn("Generated", headline)

    def test_exit_zero_without_a_status_line_is_still_exit_zero(self):
        updated, headline = watch.describe_result(0, "")
        self.assertTrue(updated)
        self.assertEqual(headline, "Generated OK")

    def test_notices_are_counted_in_the_headline(self):
        out = self.line(result="ok", exit=0, fatal=0, errors=0, warnings=0,
                        notices=2, outputs="published")
        updated, headline = watch.describe_result(0, out)
        self.assertTrue(updated)
        self.assertEqual(headline, "Generated OK (2 notice(s))")

    def test_mixed_output_tree_is_called_out(self):
        out = self.line(result="fatal", exit=1, fatal=1, errors=0,
                        warnings=0, notices=0, outputs="inconsistent")
        updated, headline = watch.describe_result(1, out)
        self.assertFalse(updated)
        self.assertIn("MIX", headline)
        self.assertIn("do not use", headline)
        # "from an earlier run" would be false for a half-published tree.
        self.assertNotIn("earlier run", headline)


class TestWatcherOptionForwarding(unittest.TestCase):
    """`watch` passes generation options through - and nothing unsafe."""

    def forwarded(self, *argv: str) -> dict:
        captured: dict = {}

        def fake_watch(**kwargs):
            captured.update(kwargs)

        saved = sys.argv
        try:
            sys.argv = ["watch", str(REPO_ROOT / "hardware" / "exports"),
                        *argv]
            with (
                mock.patch.object(watch, "watch_and_regenerate", fake_watch),
                mock.patch.object(watch.signal, "signal"),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                watch.main()
        finally:
            sys.argv = saved
        return captured

    def test_no_options_forwards_nothing(self):
        self.assertEqual(self.forwarded()["cli_options"], [])

    def test_each_generation_option_is_forwarded(self):
        options = self.forwarded(
            "--strict", "--allow-numeric-pins", "--no-micropython",
            "--no-arduino", "--no-markdown",
            "--ignore-pin", "NC1", "--ignore-pin", "NC2",
        )["cli_options"]
        self.assertEqual(
            options,
            ["--strict", "--allow-numeric-pins", "--no-micropython",
             "--no-arduino", "--no-markdown",
             "--ignore-pin", "NC1", "--ignore-pin", "NC2"],
        )

    def test_diagnostics_file_is_forwarded_as_an_absolute_path(self):
        options = self.forwarded(
            "--diagnostics-file", "run.json",
        )["cli_options"]
        self.assertEqual(options[0], "--diagnostics-file")
        self.assertTrue(Path(options[1]).is_absolute())
        self.assertEqual(Path(options[1]).name, "run.json")

    def test_allow_errors_cannot_be_passed_to_the_watcher(self):
        # An unattended loop must never be able to produce INVALID files.
        with self.assertRaises(SystemExit) as caught:
            self.forwarded("--allow-errors")
        self.assertEqual(caught.exception.code, 2)

    def test_watcher_source_never_mentions_allow_errors(self):
        text = (REPO_ROOT / "tools" / "pinmapgen" / "watch.py").read_text(
            encoding="utf-8",
        )
        self.assertNotIn("allow-errors", text)
        self.assertNotIn("allow_errors", text)

    def test_forwarded_options_are_accepted_by_the_cli(self):
        # Every option the watcher can forward must exist in the CLI, or
        # each regeneration would fail with a usage error.
        from tools.pinmapgen import cli

        help_out = io.StringIO()
        saved = sys.argv
        try:
            sys.argv = ["pinmapgen", "--help"]
            with (
                contextlib.redirect_stdout(help_out),
                self.assertRaises(SystemExit),
            ):
                cli.main()
        finally:
            sys.argv = saved
        for option in ("--strict", "--allow-numeric-pins", "--ignore-pin",
                       "--no-micropython", "--no-arduino", "--no-markdown",
                       "--diagnostics-file", "--mermaid", "--profile-dir"):
            with self.subTest(option=option):
                self.assertIn(option, help_out.getvalue())


class _OneShotWatcher:
    """Stands in for SimpleFileWatcher: fires the callback once per file."""

    def __init__(self, watch_paths, callback, poll_interval):
        self.watch_paths = watch_paths
        self.callback = callback

    def start(self) -> None:
        for path in sorted(self.watch_paths):
            self.callback(path)


class TestWatcherRegeneratesForReal(TempDirTestCase):
    """The regeneration callback, end to end: real subprocess, real files."""

    def regenerate(self, source: Path, *options: str) -> str:
        printed = io.StringIO()
        with (
            mock.patch.object(watch, "SimpleFileWatcher", _OneShotWatcher),
            contextlib.redirect_stdout(printed),
        ):
            watch.watch_and_regenerate(
                source, mcu="rp2040", mcu_ref="U1", out_root=self.out,
                poll_interval=0.01, cli_options=list(options),
            )
        return printed.getvalue()

    def test_clean_change_is_generated(self):
        text = self.regenerate(self.csv(CLEAN))
        self.assertIn("Generated OK", text)
        self.assertNotIn("ERROR:", text)
        self.assertTrue((self.out / OUTPUT_FILES["json"]).is_file())

    def test_warning_is_shown_with_its_message(self):
        text = self.regenerate(self.csv(WITH_WARNING))
        self.assertIn("Generated WITH WARNINGS", text)
        self.assertIn("[W305]", text)
        self.assertTrue((self.out / OUTPUT_FILES["json"]).is_file())

    def test_invalid_change_keeps_the_old_files_and_says_so(self):
        source = self.csv(CLEAN)
        self.regenerate(source)
        before = tree_digest(self.out)
        self.assertTrue(before)

        source.write_text(
            "Net,Pin,Component,RefDes\n" + WITH_ERROR, encoding="utf-8",
        )
        text = self.regenerate(source)

        self.assertIn("ERROR: VALIDATION FAILED", text)
        self.assertIn("[E201]", text)
        self.assertNotIn("Generated", text)
        after = tree_digest(self.out)
        marker = after.pop(MARKER, None)
        self.assertIsNotNone(
            marker, "the stale files must be flagged as not from this run",
        )
        self.assertEqual(after, before)

    def test_first_run_with_an_error_writes_nothing(self):
        text = self.regenerate(self.csv(WITH_ERROR))
        self.assertIn("ERROR: VALIDATION FAILED", text)
        self.assertEqual(tree_digest(self.out), {})

    def test_strict_is_honoured(self):
        text = self.regenerate(self.csv(WITH_WARNING), "--strict")
        self.assertIn("ERROR: VALIDATION FAILED", text)
        self.assertEqual(tree_digest(self.out), {})

    def test_unreadable_input_is_a_failure_not_a_generation(self):
        text = self.regenerate(self.write("netlist.csv", "Foo,Bar\n1,2\n"))
        self.assertIn("ERROR: FAILED", text)
        self.assertIn("[F003]", text)
        self.assertNotIn("Generated", text)
        self.assertEqual(tree_digest(self.out), {})


def _ulp_code(name: str) -> str:
    """ULP source with ``//`` comments removed (string literals kept)."""
    text = (REPO_ROOT / "fusion_addin" / name).read_text(encoding="utf-8")
    lines = []
    for line in text.splitlines():
        out, in_string, i = [], False, 0
        while i < len(line):
            ch = line[i]
            if in_string:
                out.append(ch)
                if ch == "\\" and i + 1 < len(line):
                    out.append(line[i + 1])
                    i += 1
                elif ch == '"':
                    in_string = False
            elif ch == '"':
                in_string = True
                out.append(ch)
            elif line.startswith("//", i):
                break
            else:
                out.append(ch)
            i += 1
        lines.append("".join(out))
    return "\n".join(lines)


GENERATING_ULPS = ("PinmapGen.ulp", "PinmapGen_Manual.ulp")


class TestUlpSourcesStatic(unittest.TestCase):
    """STATIC checks of the ULP source text - the ULPs are NOT executed.

    These guard the reviewed decision logic against regression. Whether
    Fusion Electronics runs it as intended is unverified until Test F9 of
    docs/FUSION_TEST_GUIDE.md has been performed.
    """

    def test_comment_stripper_keeps_code_and_strings(self):
        code = _ulp_code("PinmapGen.ulp")
        self.assertIn("int strictMode", code)
        self.assertNotIn("// ", code.split('"')[0])
        self.assertIn('" --strict"', code)

    def test_outcome_comes_from_exit_code_and_status_line(self):
        for name in GENERATING_ULPS:
            with self.subTest(ulp=name):
                code = _ulp_code(name)
                self.assertIn("int cliResult = system(pinmapCmd);", code)
                self.assertIn("exit $LASTEXITCODE", code)
                self.assertIn(
                    'string runResult = statusField(logContent, "result");',
                    code,
                )
                self.assertIn("string statusField(", code)
                self.assertIn("int runNeedsReview(", code)

    def test_message_text_is_no_longer_searched_for_problems(self):
        # 0.5.2 decided success by looking for words in the log.
        for name in GENERATING_ULPS:
            with self.subTest(ulp=name):
                code = _ulp_code(name)
                self.assertNotIn("logHasIssues", code)
                for word in ('"ERROR"', '"WARNING"', '"Error"', '"error"'):
                    self.assertNotIn(f"strstr(logContent, {word})", code)

    def test_status_line_is_searched_from_the_end_of_the_log(self):
        for name in GENERATING_ULPS:
            with self.subTest(ulp=name):
                code = _ulp_code(name)
                self.assertIn('strrstr(logText, "PINMAPGEN-STATUS:")', code)
                self.assertNotIn('strstr(logText, "PINMAPGEN-STATUS:")',
                                 code.replace("strrstr", "LAST"))

    def test_success_dialog_needs_exit_zero_ok_and_nothing_to_review(self):
        for name in GENERATING_ULPS:
            with self.subTest(ulp=name):
                code = _ulp_code(name)
                chain = code[code.index("int cliResult = system(pinmapCmd);"):]
                first_if = chain[chain.index("if ("):]
                condition = first_if[:first_if.index("{")]
                self.assertEqual(
                    " ".join(condition.split()),
                    'if (cliResult == 0 && runResult == "ok" '
                    "&& !runNeedsReview(logContent))",
                )
                # The success message is built only inside that first branch.
                branch_end = first_if.index("} else if")
                self.assertEqual(code.count("string successMsg"), 1)
                self.assertIn("string successMsg", first_if[:branch_end])

    def test_every_exit_code_has_its_own_branch(self):
        for name in GENERATING_ULPS:
            with self.subTest(ulp=name):
                code = _ulp_code(name)
                chain = code[code.index("int cliResult = system(pinmapCmd);"):]
                order = [
                    chain.index('cliResult == 0 && runResult == "ok" &&'),
                    chain.index('cliResult == 0 && (runResult == "ok" ||'),
                    chain.index("} else if (cliResult == 0) {"),
                    chain.index("} else if (cliResult == 3) {"),
                    chain.index("} else if (cliResult == 2) {"),
                    chain.index('} else if (logContent != "") {'),
                ]
                self.assertEqual(order, sorted(order))

    def test_failure_branches_do_not_claim_success(self):
        for name in GENERATING_ULPS:
            with self.subTest(ulp=name):
                code = _ulp_code(name)
                failures = code[code.index("} else if (cliResult == 3) {"):]
                for phrase in ("Success", "Complete!", "Pinmap Generated"):
                    self.assertNotIn(phrase, failures)
                for title in (
                    "Pinmap NOT Generated - Validation Failed",
                    "Pinmap NOT Generated - Command Rejected",
                    "Pinmap NOT Generated - Fatal Error",
                ):
                    self.assertIn(title, failures)
                # Old files in the folder are called out as not current.
                self.assertIn("EARLIER", failures)

    def test_failure_branches_do_not_open_the_output_folder(self):
        # Opening Explorer on old files after a failed run invites their use.
        for name in GENERATING_ULPS:
            with self.subTest(ulp=name):
                code = _ulp_code(name)
                failures = code[code.index("} else if (cliResult == 3) {"):]
                self.assertNotIn('system("explorer', failures)

    def test_allow_errors_is_never_passed(self):
        for name in (*GENERATING_ULPS, "export_netlist.ulp"):
            with self.subTest(ulp=name):
                self.assertNotIn("allow-errors", _ulp_code(name))

    def test_strict_is_only_passed_when_the_user_ticked_it(self):
        code = _ulp_code("PinmapGen.ulp")
        self.assertEqual(code.count("--strict"), 1)
        guarded = re.search(
            r'if \(strictMode\) \{\s*pinmapCmd \+= " --strict";\s*\}', code,
        )
        self.assertIsNotNone(guarded)
        self.assertIn("int strictMode = 0;", code)
        # The manual ULP has no Strict control and never passes the flag.
        self.assertNotIn("--strict", _ulp_code("PinmapGen_Manual.ulp"))

    def test_numeric_pin_opt_in_is_never_passed(self):
        # A ULP exports pin NAMES; opting in to numbers would hide a
        # symbol that exports pad numbers.
        for name in GENERATING_ULPS:
            with self.subTest(ulp=name):
                self.assertNotIn("allow-numeric-pins", _ulp_code(name))

    def test_fusion_test_guide_admits_the_ulp_is_unverified(self):
        guide = (REPO_ROOT / "docs" / "FUSION_TEST_GUIDE.md").read_text(
            encoding="utf-8",
        )
        self.assertIn("Test F9", guide)
        self.assertIn("not yet run in Fusion", guide)


if __name__ == "__main__":
    unittest.main()
