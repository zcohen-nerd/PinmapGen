"""0.6.0 - unified diagnostics, exit codes and failure semantics.

Covers PMG-008 (errors exit 0), PMG-012 (no single diagnostic model),
PMG-037 (exit code 2 overloaded) and PMG-025 (console encoding crash).
"""

from __future__ import annotations

import json
import random
import unittest

from tests.v060_support import (
    MARKER,
    OUTPUT_FILES,
    TempDirTestCase,
    load_json,
    run_cli,
    run_cli_subprocess,
    tree_digest,
)
from tools.pinmapgen.diagnostics import (
    CODES,
    EXIT_FATAL,
    EXIT_OK,
    EXIT_USAGE,
    EXIT_VALIDATION,
    Diagnostic,
    DiagnosticCollector,
    PinmapGenError,
    Severity,
    render,
)

CLEAN = "LED,GP5,RP2040,U1\nBTN,GP6,RP2040,U1\n"
WARNING_ONLY = "VIN,GP10,RP2040,U1\nLED,GP5,RP2040,U1\n"  # W303 rail on GPIO
NOTICE_ONLY = "SPI,GP5,RP2040,U1\n"  # N301: reserved identifier renamed
ERRORS = (
    "A,GP5,RP2040,U1\n"       # E301 with B
    "B,GP5,RP2040,U1\n"
    "C,GP99,RP2040,U1\n"      # E201
    "VIN,GP10,RP2040,U1\n"    # W303
    "SPI,GP7,RP2040,U1\n"     # N301
)


class TestDiagnosticModel(unittest.TestCase):
    """The typed diagnostic and its collector."""

    def test_code_letter_matches_default_severity(self):
        letters = {"F": Severity.FATAL, "E": Severity.ERROR,
                   "W": Severity.WARNING, "N": Severity.NOTICE,
                   "I": Severity.INFO}
        for code, (slug, severity) in CODES.items():
            self.assertEqual(letters[code[0]], severity, code)
            self.assertRegex(code, r"^[FEWNI]\d{3}$")
            self.assertRegex(slug, r"^[a-z0-9]+(-[a-z0-9]+)*$")
        slugs = [slug for slug, _ in CODES.values()]
        self.assertEqual(len(slugs), len(set(slugs)), "slugs must be unique")

    def test_all_five_severities_exist_and_are_ordered(self):
        self.assertLess(Severity.INFO, Severity.NOTICE)
        self.assertLess(Severity.NOTICE, Severity.WARNING)
        self.assertLess(Severity.WARNING, Severity.ERROR)
        self.assertLess(Severity.ERROR, Severity.FATAL)

    def test_diagnostic_carries_every_required_field(self):
        collector = DiagnosticCollector(
            mcu="rp2040", mcu_ref="U1", source_file="board.csv",
        )
        diag = collector.add(
            "E201", "Pin 'X' is unknown", stage="normalize", line=7,
            net="LED", raw_pin="X", pin=None, output_format=None,
            hint="Use the MCU's pin name.",
        )
        as_dict = diag.to_dict()
        self.assertEqual(
            as_dict,
            {
                "code": "E201", "name": "pin-unknown", "severity": "ERROR",
                "stage": "normalize", "message": "Pin 'X' is unknown",
                "source_file": "board.csv", "line": 7, "mcu": "rp2040",
                "mcu_ref": "U1", "net": "LED", "raw_pin": "X",
                "hint": "Use the MCU's pin name.",
            },
        )
        # Fields with no value are omitted, never null.
        self.assertNotIn("pin", as_dict)
        self.assertNotIn("output_format", as_dict)
        json.dumps(as_dict)

    def test_console_form(self):
        diag = Diagnostic("E201", Severity.ERROR, "normalize", "Bad pin",
                          line=4, hint="Fix it.")
        self.assertEqual(
            diag.format(), "ERROR [E201] line 4: Bad pin. Hint: Fix it."
        )

    def test_unregistered_code_is_refused(self):
        with self.assertRaises(KeyError):
            DiagnosticCollector().add("E999", "nope", stage="cli")

    def test_exact_repeats_are_recorded_once(self):
        collector = DiagnosticCollector()
        for _ in range(3):
            collector.add("W301", "GPIO0 is a strap", stage="validate",
                          pin="GPIO0")
        self.assertEqual(len(collector), 1)

    def test_empty_collector_is_still_truthy(self):
        self.assertTrue(DiagnosticCollector())

    def test_order_does_not_depend_on_insertion_order(self):
        items = [
            ("E201", "pin b", "normalize", {"net": "B", "line": 9}),
            ("E201", "pin a", "normalize", {"net": "A", "line": 30}),
            ("W305", "multi", "validate", {"net": "Z"}),
            ("F001", "missing", "input", {}),
            ("N101", "dialect", "input", {"line": 1}),
            ("I201", "non gpio", "normalize", {}),
            ("E101", "quote", "input", {"line": 3}),
        ]
        rng = random.Random(1234)
        reference = None
        for _ in range(50):
            rng.shuffle(items)
            collector = DiagnosticCollector()
            for code, message, stage, details in items:
                collector.add(code, message, stage=stage, **details)
            ordered = [(d.code, d.message) for d in collector.sorted()]
            if reference is None:
                reference = ordered
            self.assertEqual(ordered, reference)
        # Most severe first; within a severity, pipeline order.
        self.assertEqual(reference[0][0], "F001")
        self.assertEqual([c for c, _ in reference[1:4]],
                         ["E101", "E201", "E201"])

    def test_exit_code_policy(self):
        def collector_with(*codes):
            collector = DiagnosticCollector()
            for code in codes:
                collector.add(code, code, stage="validate")
            return collector

        self.assertEqual(collector_with().exit_code(), EXIT_OK)
        self.assertEqual(collector_with("I201", "N201").exit_code(), EXIT_OK)
        self.assertEqual(
            collector_with("I201", "N201").exit_code(strict=True), EXIT_OK
        )
        self.assertEqual(collector_with("W305").exit_code(), EXIT_OK)
        self.assertEqual(
            collector_with("W305").exit_code(strict=True), EXIT_VALIDATION
        )
        self.assertEqual(collector_with("E301").exit_code(), EXIT_VALIDATION)
        self.assertEqual(
            collector_with("E301", "F001").exit_code(), EXIT_FATAL
        )
        self.assertEqual(
            (EXIT_OK, EXIT_FATAL, EXIT_USAGE, EXIT_VALIDATION), (0, 1, 2, 3)
        )

    def test_fatal_returns_exception_carrying_the_diagnostic(self):
        collector = DiagnosticCollector()
        error = collector.fatal("F001", "no such file", stage="input")
        self.assertIsInstance(error, PinmapGenError)
        self.assertEqual(error.diagnostic.code, "F001")
        self.assertTrue(collector.has_fatal)

    def test_render_caps_per_code_and_says_so(self):
        collector = DiagnosticCollector()
        for n in range(25):
            collector.add("E201", f"pin {n:02d}", stage="normalize")
        collector.add("W305", "one warning", stage="validate")
        lines = render(collector.sorted())
        self.assertEqual(sum(ln.startswith("ERROR [E201]") for ln in lines), 10)
        self.assertIn("WARNING [W305] one warning", lines)
        self.assertTrue(
            lines[-1].startswith("... 15 more [E201] message(s) not shown "
                                 "(25 total")
        )
        self.assertEqual(len(render(collector.sorted(), cap=None)), 26)
        # The counts never depend on what was printed.
        self.assertEqual(collector.count(Severity.ERROR), 25)


class TestExitCodes(TempDirTestCase):
    """0 ok / 1 fatal / 2 usage / 3 validation - one meaning each."""

    def assert_nothing_written(self):
        self.assertEqual(tree_digest(self.out), {})

    def test_clean_run_exits_0(self):
        result = self.generate(self.csv(CLEAN))
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            result.status,
            {"result": "ok", "exit": "0", "fatal": "0", "errors": "0",
             "warnings": "0", "notices": "0", "outputs": "published"},
        )
        self.assertTrue((self.out / OUTPUT_FILES["json"]).exists())

    def test_warning_exits_0_by_default_and_3_under_strict(self):
        source = self.csv(WARNING_ONLY)
        result = self.generate(source)
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.status["result"], "ok-with-warnings")
        self.assertEqual(result.codes(), ["W303"])

        strict = self.generate(source, "--strict", out=self.tmp / "strict")
        self.assertEqual(strict.code, 3)
        self.assertEqual(strict.status["result"], "validation-failed")
        self.assertEqual(strict.status["outputs"], "unchanged")
        self.assertIn("warnings are blocking under --strict", strict.stderr)
        self.assertEqual(tree_digest(self.tmp / "strict"), {})

    def test_notice_never_blocks_even_under_strict(self):
        result = self.generate(self.csv(NOTICE_ONLY), "--strict")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N301"])
        self.assertEqual(result.status["notices"], "1")
        self.assertEqual(result.status["result"], "ok")

    def test_error_exits_3_without_strict_and_writes_nothing(self):
        result = self.generate(self.csv(ERRORS))
        self.assertEqual(result.code, 3)
        self.assertEqual(result.status["result"], "validation-failed")
        self.assertEqual(result.status["errors"], "2")
        self.assertNotIn("Pinmap files generated", result.stdout)
        self.assert_nothing_written()

    def test_error_exits_3_under_strict_too(self):
        result = self.generate(self.csv(ERRORS), "--strict")
        self.assertEqual(result.code, 3)
        self.assert_nothing_written()

    def test_no_signal_pins_is_an_error(self):
        result = self.generate(self.csv("A,FOO,RP2040,U1\nB,BAR,RP2040,U1\n"))
        self.assertEqual(result.code, 3)
        self.assertIn("E302", result.codes())
        self.assert_nothing_written()

    def test_missing_input_is_fatal_exit_1(self):
        result = self.generate(self.tmp / "nope.csv")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F001"])
        self.assertEqual(result.status["result"], "fatal")
        self.assert_nothing_written()

    def test_unknown_profile_is_fatal_exit_1(self):
        result = self.generate(self.csv(CLEAN), mcu="not_a_chip")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F008"])
        self.assertIn("rp2040", result.stderr)  # lists what is available

    def test_reference_not_found_is_fatal_exit_1(self):
        result = self.generate(self.csv(CLEAN), ref="U9")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F010"])
        self.assertIn("U1", result.stderr)

    def test_usage_errors_exit_2_and_only_usage_errors_do(self):
        source = self.csv(CLEAN)
        missing = run_cli("--csv", source, "--out-root", self.out)
        self.assertEqual(missing.code, 2)
        self.assertEqual(missing.status["result"], "usage-error")
        self.assertEqual(missing.status["exit"], "2")
        both = run_cli(
            "--csv", source, "--mcu", "rp2040", "--mcu-ref", "U1",
            "--out-root", self.out, "--strict", "--allow-errors",
        )
        self.assertEqual(both.code, 2)
        self.assertIn("not allowed with", both.stderr)
        self.assert_nothing_written()
        # PMG-037: no validation outcome uses exit code 2 any more.
        for body, extra in ((ERRORS, ()), (ERRORS, ("--strict",)),
                            (WARNING_ONLY, ("--strict",))):
            code = self.generate(self.csv(body), *extra,
                                 out=self.tmp / "x").code
            self.assertEqual(code, 3)

    def test_internal_error_is_fatal_not_a_traceback(self):
        from tools.pinmapgen import cli

        original = cli.attach_provenance
        cli.attach_provenance = lambda *a, **k: 1 / 0
        try:
            result = self.generate(self.csv(CLEAN))
        finally:
            cli.attach_provenance = original
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F099"])
        self.assertIn("ZeroDivisionError", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assert_nothing_written()


class TestAllowErrors(TempDirTestCase):
    """--allow-errors: inspect a failing pin map without trusting it."""

    def test_writes_clearly_invalid_artifacts_in_a_separate_directory(self):
        result = self.generate(self.csv(ERRORS), "--allow-errors")
        self.assertEqual(result.code, 3)
        self.assertEqual(result.status["outputs"], "invalid-artifacts")
        self.assertEqual(result.status["result"], "validation-failed")
        invalid = self.out / "pinmapgen-invalid"
        # Nothing at the normal locations.
        for rel in OUTPUT_FILES.values():
            self.assertFalse((self.out / rel).exists(), rel)

        doc = load_json(invalid / OUTPUT_FILES["json"])
        self.assertIs(doc["generation"]["valid"], False)
        self.assertEqual(doc["generation"]["status"], "invalid")
        self.assertIs(doc["generation"]["options"]["allow_errors"], True)

        header = (invalid / OUTPUT_FILES["arduino"]).read_text("utf-8")
        self.assertIn('#error "PinmapGen: INVALID', header)
        self.assertLess(header.index("#error"), header.index("#include"))

        module = (invalid / OUTPUT_FILES["micropython"]).read_text("utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            exec(compile(module, "pinmap_micropython.py", "exec"), {})
        self.assertIn("INVALID", str(ctx.exception))

        markdown = (invalid / OUTPUT_FILES["markdown"]).read_text("utf-8")
        self.assertIn("> **INVALID", markdown)
        self.assertIn("INVALID artifacts", result.stderr)

    def test_never_invents_a_pin_for_a_rejected_connection(self):
        self.generate(self.csv(ERRORS), "--allow-errors")
        doc = load_json(self.out / "pinmapgen-invalid" / OUTPUT_FILES["json"])
        self.assertNotIn("C", doc["pins"])
        rejected = [c for c in doc["connections"] if c["kind"] == "rejected"]
        self.assertEqual(
            [(c["net"], c["raw_pin"]) for c in rejected], [("C", "GP99")]
        )
        self.assertNotIn("pin", rejected[0])
        mapped = {p for pins in doc["pins"].values() for p in pins}
        self.assertNotIn("GP99", mapped)

    def test_does_not_replace_a_previously_valid_output_set(self):
        self.assertEqual(self.generate(self.csv(CLEAN)).code, 0)
        valid_before = tree_digest(self.out)
        result = self.generate(self.csv(ERRORS), "--allow-errors")
        self.assertEqual(result.code, 3)
        after = tree_digest(self.out)
        for rel, digest in valid_before.items():
            self.assertEqual(after[rel], digest, rel)
        self.assertIn(MARKER, after)
        self.assertTrue(
            any(rel.startswith("pinmapgen-invalid/") for rel in after)
        )

    def test_does_not_override_a_fatal_error(self):
        result = self.generate(self.tmp / "missing.csv", "--allow-errors")
        self.assertEqual(result.code, 1)
        self.assertEqual(tree_digest(self.out), {})

    def test_has_no_effect_on_a_valid_pin_map(self):
        result = self.generate(self.csv(CLEAN), "--allow-errors")
        self.assertEqual(result.code, 0, result.stderr)
        doc = load_json(self.out / OUTPUT_FILES["json"])
        self.assertIs(doc["generation"]["valid"], True)
        self.assertFalse((self.out / "pinmapgen-invalid").exists())
        header = (self.out / OUTPUT_FILES["arduino"]).read_text("utf-8")
        self.assertNotIn("#error", header)

    def test_warnings_alone_are_published_normally(self):
        result = self.generate(self.csv(WARNING_ONLY), "--allow-errors")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertTrue((self.out / OUTPUT_FILES["json"]).exists())


class TestOneSourceOfTruth(TempDirTestCase):
    """Console, counts, exit code, log, report and JSON never disagree."""

    def test_every_view_of_a_failed_run_agrees(self):
        report = self.tmp / "report.json"
        log = self.tmp / "run.log"
        result = self.generate(
            self.csv(ERRORS), "--diagnostics-file", report,
            "--log-file", log, "--verbose",
        )
        doc = load_json(report)
        self.assertEqual(doc["schema"], "pinmapgen-diagnostics/1")
        self.assertEqual(doc["exit_code"], result.code)
        self.assertEqual(doc["result"], result.status["result"])
        self.assertEqual(doc["outputs"]["state"], "unchanged")
        self.assertEqual(doc["outputs"]["files"], [])

        by_severity: dict[str, int] = {}
        for diag in doc["diagnostics"]:
            key = diag["severity"].lower()
            by_severity[key] = by_severity.get(key, 0) + 1
        self.assertEqual(
            {k: v for k, v in doc["counts"].items() if v}, by_severity
        )
        self.assertEqual(result.status["errors"], str(doc["counts"]["error"]))
        self.assertEqual(
            result.status["warnings"], str(doc["counts"]["warning"])
        )
        self.assertEqual(
            result.status["notices"], str(doc["counts"]["notice"])
        )
        # Every diagnostic of NOTICE or above was printed, in the same
        # order, and the log holds exactly what the console showed.
        printed = result.codes()
        expected = [d["code"] for d in doc["diagnostics"]
                    if d["severity"] != "INFO"]
        self.assertEqual(printed, expected)
        log_text = log.read_text(encoding="utf-8")
        for line in result.stderr.splitlines():
            self.assertIn(line, log_text)
        self.assertIn("PINMAPGEN-STATUS: result=validation-failed", log_text)

    def test_successful_run_report_matches_pinmap_json(self):
        report = self.tmp / "report.json"
        body = WARNING_ONLY + NOTICE_ONLY.replace("GP5", "GP7")
        result = self.generate(
            self.csv(body), "--diagnostics-file", report,
        )
        self.assertEqual(result.code, 0, result.stderr)
        doc = load_json(report)
        pinmap = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(doc["diagnostics"], pinmap["diagnostics"])
        self.assertEqual(doc["counts"], pinmap["metadata"]["diagnostic_counts"])
        self.assertEqual(doc["generation_id"], pinmap["generation"]["id"])
        self.assertEqual(doc["outputs"]["state"], "published")
        self.assertEqual(
            sorted(doc["outputs"]["files"]),
            sorted(rel for fmt, rel in OUTPUT_FILES.items()
                   if fmt != "mermaid"),
        )
        # Legacy summary lists are views of the same collection.
        self.assertEqual(
            pinmap["metadata"]["validation_warnings"],
            [d["message"] for d in pinmap["diagnostics"]
             if d["severity"] == "WARNING"],
        )

    def test_report_is_written_for_fatal_and_usage_errors(self):
        report = self.tmp / "fatal.json"
        result = self.generate(
            self.tmp / "missing.csv", "--diagnostics-file", report,
        )
        self.assertEqual(result.code, 1)
        doc = load_json(report)
        self.assertEqual((doc["result"], doc["exit_code"]), ("fatal", 1))
        self.assertEqual([d["code"] for d in doc["diagnostics"]], ["F001"])

        usage = self.tmp / "usage.json"
        result = run_cli("--csv", self.csv(CLEAN), "--diagnostics-file", usage)
        self.assertEqual(result.code, 2)
        doc = load_json(usage)
        self.assertEqual((doc["result"], doc["exit_code"]), ("usage-error", 2))

    def test_diagnostics_have_source_line_and_identity(self):
        report = self.tmp / "report.json"
        self.generate(self.csv(ERRORS), "--diagnostics-file", report)
        unknown = next(
            d for d in load_json(report)["diagnostics"] if d["code"] == "E201"
        )
        self.assertEqual(unknown["line"], 4)
        self.assertEqual(unknown["net"], "C")
        self.assertEqual(unknown["raw_pin"], "GP99")
        self.assertEqual(unknown["mcu"], "rp2040")
        self.assertEqual(unknown["mcu_ref"], "U1")
        self.assertEqual(unknown["source_file"], "netlist.csv")
        self.assertEqual(unknown["stage"], "normalize")
        self.assertTrue(unknown["hint"])


class TestFailedRunsDoNotLookCurrent(TempDirTestCase):
    """A failed run must not let older files pass as its result."""

    def test_failure_after_success_is_marked_and_changes_nothing(self):
        self.assertEqual(self.generate(self.csv(CLEAN)).code, 0)
        before = tree_digest(self.out)

        result = self.generate(self.csv(ERRORS))
        self.assertEqual(result.code, 3)
        self.assertIn("EARLIER run", result.stderr)
        self.assertIn("do NOT reflect this input", result.stderr)
        after = tree_digest(self.out)
        marker = after.pop(MARKER)
        self.assertTrue(marker)
        self.assertEqual(after, before)
        text = (self.out / MARKER).read_text(encoding="utf-8")
        self.assertIn("FAILED", text)
        self.assertIn("validation-failed (exit code 3)", text)
        self.assertIn("netlist.csv", text)

        # The next successful run removes the marker.
        self.assertEqual(self.generate(self.csv(CLEAN)).code, 0)
        self.assertFalse((self.out / MARKER).exists())

    def test_no_marker_when_there_is_nothing_stale_to_mistake(self):
        result = self.generate(self.csv(ERRORS))
        self.assertEqual(result.code, 3)
        self.assertNotIn("EARLIER run", result.stderr)
        self.assertEqual(tree_digest(self.out), {})


class TestConsoleEncoding(TempDirTestCase):
    """PMG-025: output must survive a console that cannot encode it."""

    def _run(self, encoding: str):
        source = self.csv("ÂµC_EN✓,GP5,RP2040,U1\nUSB_D+,GP6,RP2040,U1\n"
                          "USB_D-,GP7,RP2040,U1\n")
        return run_cli_subprocess(
            "--csv", source, "--mcu", "rp2040", "--mcu-ref", "U1",
            "--out-root", self.out, "--verbose",
            env={"PYTHONIOENCODING": encoding, "PYTHONUTF8": "0"},
        )

    def test_verbose_run_on_legacy_code_pages(self):
        # The audit saw the crash on cp437, cp850, cp932, cp936, cp949 and
        # ASCII; cp1252 and UTF-8 are the common Windows and POSIX cases.
        for encoding in ("cp437", "cp850", "cp932", "cp936", "cp949",
                         "ascii", "cp1252", "utf-8"):
            with self.subTest(encoding=encoding):
                result = self._run(encoding)
                self.assertEqual(
                    result.returncode, 0,
                    result.stderr.decode(encoding, "replace"),
                )
                self.assertNotIn(b"Traceback", result.stderr)
                self.assertNotIn(b"UnicodeEncodeError", result.stderr)
                self.assertIn(b"PINMAPGEN-STATUS: result=ok", result.stdout)

    def test_own_messages_are_ascii(self):
        result = run_cli_subprocess(
            "--csv", self.csv(ERRORS), "--mcu", "rp2040", "--mcu-ref", "U1",
            "--out-root", self.out, "--verbose",
            env={"PYTHONIOENCODING": "utf-8"},
        )
        self.assertTrue(result.stdout.isascii())
        self.assertTrue(result.stderr.isascii())


if __name__ == "__main__":
    unittest.main()
