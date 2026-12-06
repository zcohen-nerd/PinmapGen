"""0.6.0 regression tests: transactional output generation.

Covers PMG-011 (a failed run could leave a mix of new and old files),
PMG-012 (outputs of a deselected format stayed behind looking current),
PMG-037 (partial output after a write error) and the release criteria
that a generation is published completely or not at all.

Failures are injected at the single ``os.replace`` indirection the
transaction uses (``tools.pinmapgen.transaction._replace``), at every
position, for both a first publication and a re-publication.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.v060_support import (
    MANIFEST,
    MARKER,
    OUTPUT_FILES,
    TempDirTestCase,
    load_json,
    tree_digest,
)
from tools.pinmapgen import cli, transaction
from tools.pinmapgen.diagnostics import DiagnosticCollector, PinmapGenError
from tools.pinmapgen.transaction import (
    LOCK_NAME,
    WORK_DIR,
    OutputTransaction,
)

GEN_A = "LED,GP1,RP2040,U1\nBTN,GP2,RP2040,U1\n"
GEN_B = "LED,GP5,RP2040,U1\nBTN,GP6,RP2040,U1\nEXTRA,GP7,RP2040,U1\n"
PINS_A = {"LED": ["GP1"], "BTN": ["GP2"]}
PINS_B = {"LED": ["GP5"], "BTN": ["GP6"], "EXTRA": ["GP7"]}

ALL_FILES = sorted([*OUTPUT_FILES.values(), MANIFEST])


class FailingReplace:
    """Stand-in for ``os.replace`` that fails on chosen calls."""

    def __init__(self, fail_on, exc=OSError("injected failure")):
        self.fail_on = fail_on  # callable(call_number) -> bool
        self.exc = exc
        self.calls = 0

    def __call__(self, src, dst):
        self.calls += 1
        if self.fail_on(self.calls):
            raise self.exc
        os.replace(src, dst)


class TransactionCase(TempDirTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.src_a = self.csv(GEN_A, name="a.csv")
        self.src_b = self.csv(GEN_B, name="b.csv")

    def publish_a(self, out: Path | None = None) -> dict[str, str]:
        result = self.generate(self.src_a, "--mermaid", out=out)
        self.assertEqual(result.code, 0, result.stderr)
        return tree_digest(out or self.out)

    def assert_no_working_files(self, out: Path | None = None) -> None:
        root = out or self.out
        self.assertFalse((root / WORK_DIR).exists(), "work dir left behind")
        self.assertFalse((root / LOCK_NAME).exists(), "lock left behind")

    @staticmethod
    def without_marker(digest: dict[str, str]) -> dict[str, str]:
        return {k: v for k, v in digest.items() if k != MARKER}


class TestPublicationIsAllOrNothing(TransactionCase):
    def _count_replaces(self, *, republish: bool) -> int:
        out = self.tmp / "count"
        if republish:
            self.publish_a(out)
        counter = FailingReplace(lambda _n: False)
        with mock.patch.object(transaction, "_replace", counter):
            result = self.generate(self.src_b, "--mermaid", out=out)
        self.assertEqual(result.code, 0, result.stderr)
        return counter.calls

    def test_step_counts_are_what_the_design_says(self):
        # 5 data files + manifest placed; on a re-publication each one is
        # backed up first. If this changes, the loops below still cover
        # every step - this only documents the expectation.
        self.assertEqual(self._count_replaces(republish=False), 6)
        self.assertEqual(self._count_replaces(republish=True), 12)

    def test_failure_at_any_step_of_a_republication_restores_the_old_set(self):
        steps = self._count_replaces(republish=True)
        for step in range(1, steps + 1):
            with self.subTest(step=step):
                out = self.tmp / f"re{step}"
                before = self.publish_a(out)
                self.assertEqual(sorted(before), ALL_FILES)
                failing = FailingReplace(lambda n, s=step: n == s)
                with mock.patch.object(transaction, "_replace", failing):
                    result = self.generate(self.src_b, "--mermaid", out=out)
                self.assertEqual(result.code, 1)
                self.assertEqual(result.codes(), ["F012"])
                self.assertEqual(result.status["result"], "fatal")
                self.assertEqual(result.status["outputs"], "unchanged")
                after = tree_digest(out)
                self.assertEqual(self.without_marker(after), before)
                # ... and the unchanged files are flagged as not current.
                self.assertIn(MARKER, after)
                self.assertIn("EARLIER", result.stderr)
                self.assert_no_working_files(out)
                self.assertEqual(
                    load_json(out / OUTPUT_FILES["json"])["pins"], PINS_A,
                )

    def test_failure_at_any_step_of_a_first_publication_leaves_nothing(self):
        steps = self._count_replaces(republish=False)
        for step in range(1, steps + 1):
            with self.subTest(step=step):
                out = self.tmp / f"first{step}"
                failing = FailingReplace(lambda n, s=step: n == s)
                with mock.patch.object(transaction, "_replace", failing):
                    result = self.generate(self.src_b, "--mermaid", out=out)
                self.assertEqual(result.code, 1)
                self.assertEqual(result.codes(), ["F012"])
                # No files, no half-created output directories, no marker
                # (there is nothing older that could be mistaken).
                self.assertEqual(list(out.rglob("*")), [])

    def test_interrupt_during_publication_is_rolled_back(self):
        for step in (2, 7, 12):
            with self.subTest(step=step):
                out = self.tmp / f"int{step}"
                before = self.publish_a(out)
                failing = FailingReplace(
                    lambda n, s=step: n == s, exc=KeyboardInterrupt(),
                )
                with mock.patch.object(transaction, "_replace", failing):
                    result = self.generate(self.src_b, "--mermaid", out=out)
                self.assertEqual(result.code, 1)
                self.assertIn("cancelled", result.stderr.lower())
                self.assertEqual(
                    self.without_marker(tree_digest(out)), before,
                )
                self.assert_no_working_files(out)

    def test_success_after_a_failed_run_publishes_and_clears_the_marker(self):
        self.publish_a()
        failing = FailingReplace(lambda n: n == 5)
        with mock.patch.object(transaction, "_replace", failing):
            self.assertEqual(self.generate(self.src_b, "--mermaid").code, 1)
        self.assertTrue((self.out / MARKER).exists())
        result = self.generate(self.src_b, "--mermaid")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(sorted(tree_digest(self.out)), ALL_FILES)
        self.assertEqual(
            load_json(self.out / OUTPUT_FILES["json"])["pins"], PINS_B,
        )

    @unittest.skipUnless(sys.platform == "win32", "Windows file locking")
    def test_file_held_open_by_another_program_on_windows(self):
        before = self.publish_a()
        # An editor holding PINOUT.md open: the pre-check can open it, but
        # replacing it fails part-way through publication.
        with (self.out / OUTPUT_FILES["markdown"]).open("rb"):
            result = self.generate(self.src_b, "--mermaid")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F012"])
        self.assertEqual(self.without_marker(tree_digest(self.out)), before)
        self.assert_no_working_files()


class TestRollbackFailureAndRecovery(TransactionCase):
    def _break_publication(self) -> tuple[dict[str, str], object]:
        before = self.publish_a()
        # Fails at the 4th replace and keeps failing, so the rollback
        # cannot put the backed-up files back either (a crash, in effect).
        failing = FailingReplace(lambda n: n >= 4)
        with mock.patch.object(transaction, "_replace", failing):
            result = self.generate(self.src_b, "--mermaid")
        return before, result

    def test_rollback_failure_is_reported_as_a_possible_mix(self):
        before, result = self._break_publication()
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F014"])
        self.assertEqual(result.status["outputs"], "inconsistent")
        self.assertIn("MIX", result.stderr)
        self.assertNotIn("No output files were written", result.stderr)
        self.assertNotIn("left unchanged", result.stderr)
        # The backup and journal are kept for the next run; the lock is
        # released so that run can start.
        self.assertTrue((self.out / WORK_DIR / "journal.json").is_file())
        self.assertFalse((self.out / LOCK_NAME).exists())
        self.assertIn(
            "MIX", (self.out / MARKER).read_text(encoding="utf-8"),
        )
        self.assertNotEqual(
            self.without_marker(
                {k: v for k, v in tree_digest(self.out).items()
                 if not k.startswith(WORK_DIR)}
            ),
            before,
            "the scenario must really leave a mixed tree, or it proves "
            "nothing about recovery",
        )

    def test_next_run_first_restores_the_last_complete_set(self):
        before, _ = self._break_publication()
        collector = DiagnosticCollector()
        with OutputTransaction(self.out, collector):
            pass  # begin() recovers; nothing is staged or published
        self.assertEqual(collector.codes(), ["N502"])
        self.assertEqual(self.without_marker(tree_digest(self.out)), before)
        self.assert_no_working_files()

    def test_next_cli_run_recovers_then_publishes_normally(self):
        self._break_publication()
        result = self.generate(self.src_b, "--mermaid")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N502"])
        self.assertEqual(sorted(tree_digest(self.out)), ALL_FILES)
        data = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(data["pins"], PINS_B)
        manifest = load_json(self.out / MANIFEST)
        self.assertEqual(manifest["generation"]["id"], data["generation"]["id"])

    def test_unreadable_journal_stops_the_run_and_touches_nothing(self):
        before = self.publish_a()
        work = self.out / WORK_DIR
        work.mkdir()
        (work / "journal.json").write_text("{not json", encoding="utf-8")
        result = self.generate(self.src_b, "--mermaid")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F014"])
        after = {
            k: v for k, v in tree_digest(self.out).items()
            if not k.startswith(WORK_DIR)
        }
        self.assertEqual(self.without_marker(after), before)
        self.assertTrue((work / "journal.json").is_file())

    def test_journal_of_a_completed_publication_needs_no_recovery(self):
        self.publish_a()
        work = self.out / WORK_DIR
        work.mkdir()
        (work / "journal.json").write_text(
            json.dumps({"schema": "pinmapgen-journal/1", "committed": True,
                        "entries": [{"rel": OUTPUT_FILES["json"],
                                     "action": "replace",
                                     "had_previous": False}]}),
            encoding="utf-8",
        )
        result = self.generate(self.src_b, "--mermaid")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), [])
        self.assertEqual(
            load_json(self.out / OUTPUT_FILES["json"])["pins"], PINS_B,
        )

    def test_journal_cannot_direct_recovery_at_unrelated_files(self):
        self.publish_a()
        victim = self.out / "notes.txt"
        victim.write_text("keep me", encoding="utf-8")
        outside = self.tmp / "outside.txt"
        outside.write_text("keep me too", encoding="utf-8")
        work = self.out / WORK_DIR
        work.mkdir()
        (work / "journal.json").write_text(
            json.dumps({"schema": "pinmapgen-journal/1", "committed": False,
                        "entries": [
                            {"rel": "notes.txt", "action": "replace",
                             "had_previous": False},
                            {"rel": "../outside.txt", "action": "replace",
                             "had_previous": False},
                        ]}),
            encoding="utf-8",
        )
        result = self.generate(self.src_b, "--mermaid")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(victim.read_text(encoding="utf-8"), "keep me")
        self.assertEqual(outside.read_text(encoding="utf-8"), "keep me too")


KILL_SCRIPT = """
import os, sys
from tools.pinmapgen import cli, transaction

kill_at = int(sys.argv[1])
calls = 0

def replace_then_die(src, dst):
    global calls
    calls += 1
    if calls == kill_at:
        os._exit(77)  # no cleanup, no rollback, no finally: a real kill
    os.replace(src, dst)

transaction._replace = replace_then_die
sys.argv = ["pinmapgen", *sys.argv[2:]]
cli.main()
"""


class TestKilledRunLeavesAWarning(TransactionCase):
    """A run that dies outright cannot report anything afterwards.

    The warning therefore has to be on disk before the first file moves,
    and stay there until the last one is in place.
    """

    def _marker_seen_at_each_step(self, *, republish: bool) -> list[str | None]:
        if republish:
            self.publish_a()
        marker = self.out / MARKER
        seen: list[str | None] = []

        def spy(src, dst):
            seen.append(
                marker.read_text(encoding="utf-8") if marker.is_file()
                else None
            )
            os.replace(src, dst)

        with mock.patch.object(transaction, "_replace", spy):
            result = self.generate(self.src_b, "--mermaid")
        self.assertEqual(result.code, 0, result.stderr)
        return seen

    def test_warning_is_on_disk_at_every_step_of_a_publication(self):
        for republish, steps in ((False, 6), (True, 12)):
            with self.subTest(republish=republish):
                if self.out.exists():
                    self._cleanup_out()
                seen = self._marker_seen_at_each_step(republish=republish)
                self.assertEqual(len(seen), steps)
                for step, text in enumerate(seen, start=1):
                    self.assertIsNotNone(text, f"no marker at step {step}")
                    self.assertIn("did not finish", text)
                    self.assertIn("MIX", text)
                    self.assertIn("Do not use", text)
                # ... and it is gone once the set is complete.
                self.assertFalse((self.out / MARKER).exists())
                self.assertEqual(sorted(tree_digest(self.out)), ALL_FILES)

    def _cleanup_out(self) -> None:
        import shutil

        shutil.rmtree(self.out)

    def _kill_during_publication(self, kill_at: int):
        return subprocess.run(
            [sys.executable, "-c", KILL_SCRIPT, str(kill_at),
             "--csv", str(self.src_b), "--mcu", "rp2040", "--mcu-ref", "U1",
             "--out-root", str(self.out), "--mermaid"],
            check=False, capture_output=True, text=True,
            cwd=Path(__file__).resolve().parents[1],
        )

    def test_process_killed_mid_publication(self):
        before = self.publish_a()
        proc = self._kill_during_publication(kill_at=6)
        self.assertEqual(proc.returncode, 77, proc.stderr)
        # The process never got to print a status line or roll back ...
        self.assertNotIn("PINMAPGEN-STATUS", proc.stdout)
        after = {
            k: v for k, v in tree_digest(self.out).items()
            if not k.startswith(WORK_DIR) and k not in (MARKER, LOCK_NAME)
        }
        self.assertNotEqual(
            after, before, "the kill must really leave a mixed tree",
        )
        # ... but the tree says so itself.
        text = (self.out / MARKER).read_text(encoding="utf-8")
        self.assertIn("did not finish", text)
        self.assertIn("MIX", text)

        # The next run restores the last complete set, then publishes.
        result = self.generate(self.src_b, "--mermaid")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertIn("N502", result.codes())
        self.assertEqual(sorted(tree_digest(self.out)), ALL_FILES)
        self.assertEqual(
            load_json(self.out / OUTPUT_FILES["json"])["pins"], PINS_B,
        )
        self.assert_no_working_files()

    def test_process_killed_during_the_first_publication(self):
        proc = self._kill_during_publication(kill_at=3)
        self.assertEqual(proc.returncode, 77, proc.stderr)
        present = [
            rel for rel in OUTPUT_FILES.values() if (self.out / rel).is_file()
        ]
        self.assertTrue(present, "the kill must leave some files behind")
        self.assertFalse((self.out / MANIFEST).exists())
        self.assertIn(
            "MIX", (self.out / MARKER).read_text(encoding="utf-8"),
        )

        # A following run that FAILS validation must not leave the partial
        # files of the killed run looking like output.
        bad = self.csv("LED,ZZ9,RP2040,U1\n", name="bad.csv")
        result = self.generate(bad, "--mermaid")
        self.assertEqual(result.code, 3)
        self.assertIn("N502", result.codes())
        self.assertEqual(
            [rel for rel in OUTPUT_FILES.values()
             if (self.out / rel).is_file()],
            [],
        )
        self.assertFalse((self.out / MARKER).exists())

    def test_rolled_back_first_publication_leaves_no_marker(self):
        failing = FailingReplace(lambda n: n == 4)
        with mock.patch.object(transaction, "_replace", failing):
            result = self.generate(self.src_b, "--mermaid")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F012"])
        self.assertEqual(tree_digest(self.out), {})

    def test_rolled_back_republication_says_files_are_from_an_earlier_run(self):
        before = self.publish_a()
        failing = FailingReplace(lambda n: n == 7)
        with mock.patch.object(transaction, "_replace", failing):
            result = self.generate(self.src_b, "--mermaid")
        self.assertEqual(result.codes(), ["F012"])
        self.assertEqual(self.without_marker(tree_digest(self.out)), before)
        text = (self.out / MARKER).read_text(encoding="utf-8")
        self.assertIn("EARLIER run", text)
        self.assertNotIn("MIX", text)


class TestReportPathsCannotClobberOutputs(TransactionCase):
    """--log-file / --diagnostics-file must not name a generated file.

    Found in the 0.6.0 self-review: the log is opened (truncated) before
    the run starts and the report is written after publication, so either
    could replace a generated file and leave a set that looks complete.
    """

    def owned_paths(self) -> list[Path]:
        rels = [*OUTPUT_FILES.values(), MANIFEST, MARKER, LOCK_NAME,
                f"{WORK_DIR}/journal.json",
                "pinmapgen-invalid/" + OUTPUT_FILES["arduino"]]
        return [self.out / rel for rel in rels]

    def test_either_option_naming_an_output_is_a_usage_error(self):
        before = self.publish_a()
        for option in ("--log-file", "--diagnostics-file"):
            for target in self.owned_paths():
                with self.subTest(option=option, target=target.name):
                    result = self.generate(
                        self.src_b, "--mermaid", option, target,
                    )
                    self.assertEqual(result.code, 2, result.stderr)
                    self.assertEqual(result.status["result"], "usage-error")
                    self.assertIn(option, result.stderr)
                    self.assertIn("choose a different path", result.stderr)
                    self.assertEqual(tree_digest(self.out), before)

    def test_the_equals_form_and_a_different_spelling_are_caught_too(self):
        before = self.publish_a()
        header = self.out / OUTPUT_FILES["arduino"]
        respelled = header.parent / ".." / "include" / header.name
        for extra in (
            [f"--log-file={header}"],
            ["--log-file", str(respelled)],
            [f"--diagnostics-file={respelled}"],
        ):
            with self.subTest(extra=extra[0][:18]):
                result = self.generate(self.src_b, "--mermaid", *extra)
                self.assertEqual(result.code, 2, result.stderr)
                self.assertEqual(tree_digest(self.out), before)

    @unittest.skipUnless(os.name == "nt", "case-insensitive paths: Windows")
    def test_different_letter_case_is_caught_on_windows(self):
        before = self.publish_a()
        header = self.out / OUTPUT_FILES["arduino"]
        shouted = header.with_name(header.name.upper())
        result = self.generate(self.src_b, "--mermaid", "--log-file", shouted)
        self.assertEqual(result.code, 2, result.stderr)
        self.assertEqual(tree_digest(self.out), before)

    def test_other_paths_inside_the_output_root_are_fine(self):
        # The Fusion ULP keeps its log in the output folder.
        log = self.out / "pinmapgen_log.txt"
        report = self.out / "pinmaps" / "run.json"
        result = self.generate(
            self.src_a, "--mermaid", "--log-file", log,
            "--diagnostics-file", report,
        )
        self.assertEqual(result.code, 0, result.stderr)
        self.assertIn("PINMAPGEN-STATUS", log.read_text(encoding="utf-8"))
        self.assertEqual(load_json(report)["result"], "ok")
        self.assertEqual(
            load_json(self.out / OUTPUT_FILES["json"])["pins"], PINS_A,
        )


class TestDestinationProblems(TransactionCase):
    def test_read_only_destination_fails_before_anything_is_replaced(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root ignores file permissions")
        before = self.publish_a()
        header = self.out / OUTPUT_FILES["arduino"]
        header.chmod(stat.S_IREAD)
        self.addCleanup(lambda: header.exists() and header.chmod(0o600))
        result = self.generate(self.src_b, "--mermaid")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F011"])
        self.assertIn("pinmap_arduino.h", result.stderr)
        self.assertEqual(self.without_marker(tree_digest(self.out)), before)
        self.assert_no_working_files()

    def test_directory_where_a_file_belongs(self):
        blocker = self.out / OUTPUT_FILES["arduino"]
        blocker.mkdir(parents=True)
        result = self.generate(self.src_a)
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F011"])
        self.assertEqual(tree_digest(self.out), {})
        self.assertTrue(blocker.is_dir())

    def test_output_root_that_is_a_file(self):
        self.out.write_text("not a directory", encoding="utf-8")
        result = self.generate(self.src_a)
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F011"])
        self.assertEqual(self.out.read_text(encoding="utf-8"), "not a directory")

    def test_write_error_while_staging_is_an_environment_fatal(self):
        def no_space(_canonical, _path):
            raise OSError(28, "No space left on device")

        before = self.publish_a()
        with mock.patch.dict(cli._EMITTERS, {"markdown": no_space}):
            result = self.generate(self.src_b, "--mermaid")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F012"])
        self.assertNotIn("defect", result.stderr)
        self.assertEqual(self.without_marker(tree_digest(self.out)), before)
        self.assert_no_working_files()


class TestStagedFilesAreVerifiedBeforePublication(TransactionCase):
    def _run_with(self, fmt, writer):
        before = self.publish_a()
        with mock.patch.dict(cli._EMITTERS, {fmt: writer}):
            result = self.generate(self.src_b, "--mermaid")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F012"])
        self.assertEqual(self.without_marker(tree_digest(self.out)), before)
        self.assert_no_working_files()
        return result

    @staticmethod
    def _write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_empty_file(self):
        result = self._run_with(
            "arduino", lambda _c, path: self._write(path, ""),
        )
        self.assertIn("is empty", result.stderr)

    def test_file_from_another_generation(self):
        result = self._run_with(
            "markdown", lambda _c, path: self._write(path, "# old pinout\n"),
        )
        self.assertIn("generation id", result.stderr)

    def test_json_that_does_not_parse(self):
        result = self._run_with(
            "json", lambda _c, path: self._write(path, '{"pins": '),
        )
        self.assertIn("not valid JSON", result.stderr)

    def test_python_that_does_not_compile(self):
        def writer(canonical, path):
            self._write(
                path, f"# {canonical['generation']['id']}\nLED = = 1\n",
            )

        result = self._run_with("micropython", writer)
        self.assertIn("not valid Python", result.stderr)

    def test_emitter_that_writes_nothing(self):
        result = self._run_with("mermaid", lambda _c, _path: None)
        self.assertIn("pinout.mmd", result.stderr)


class TestLock(TransactionCase):
    def setUp(self) -> None:
        super().setUp()
        patcher = mock.patch.object(transaction, "_LOCK_WAIT_SECONDS", 0.2)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.out.mkdir()
        self.lock = self.out / LOCK_NAME

    def _write_lock(self, pid, *, age: float = 0.0) -> None:
        self.lock.write_text(
            json.dumps({"pid": pid, "created": time.time() - age}),
            encoding="utf-8",
        )
        if age:
            then = time.time() - age
            os.utime(self.lock, (then, then))

    @staticmethod
    def _dead_pid() -> int:
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        proc.wait()
        return proc.pid

    def test_live_lock_blocks_the_run_and_is_not_stolen(self):
        self._write_lock(os.getpid())
        result = self.generate(self.src_a)
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F013"])
        self.assertTrue(self.lock.exists(), "someone else's lock was removed")
        self.assertEqual(
            sorted(p.name for p in self.out.iterdir()), [LOCK_NAME],
        )

    def test_unreadable_recent_lock_is_treated_as_live(self):
        self.lock.write_text("???", encoding="utf-8")
        result = self.generate(self.src_a)
        self.assertEqual(result.codes(), ["F013"])
        self.assertTrue(self.lock.exists())

    def test_lock_of_a_dead_process_is_cleared_with_a_notice(self):
        self._write_lock(self._dead_pid())
        result = self.generate(self.src_a)
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N503"])
        self.assertFalse(self.lock.exists())

    def test_very_old_lock_is_cleared_with_a_notice(self):
        self._write_lock(os.getpid(), age=transaction.STALE_LOCK_SECONDS + 60)
        result = self.generate(self.src_a)
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N503"])

    def test_lock_is_released_after_success_and_after_failure(self):
        self.assertEqual(self.generate(self.src_a).code, 0)
        self.assertFalse(self.lock.exists())
        failing = FailingReplace(lambda n: n == 1)
        with mock.patch.object(transaction, "_replace", failing):
            self.assertEqual(self.generate(self.src_b).code, 1)
        self.assertFalse(self.lock.exists())

    def test_second_transaction_cannot_start_while_one_is_open(self):
        with OutputTransaction(self.out, DiagnosticCollector()):
            second = DiagnosticCollector()
            with self.assertRaises(PinmapGenError):
                OutputTransaction(self.out, second).begin()
            self.assertEqual(second.codes(), ["F013"])
            self.assertTrue(self.lock.exists())
        self.assertFalse(self.lock.exists())


class TestStaleArtifacts(TransactionCase):
    MMD = OUTPUT_FILES["mermaid"]

    def test_owned_output_of_a_deselected_format_is_removed_and_reported(self):
        self.publish_a()
        result = self.generate(self.src_b)  # no --mermaid this time
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N501"])
        self.assertIn("pinout.mmd", result.stderr)
        self.assertFalse((self.out / self.MMD).exists())
        manifest = load_json(self.out / MANIFEST)
        self.assertNotIn(self.MMD, manifest["files"])
        self.assertEqual(
            sorted(tree_digest(self.out)),
            sorted(set(ALL_FILES) - {self.MMD}),
        )

    def test_each_optional_format_is_cleaned_up_when_deselected(self):
        for flag, fmt in (("--no-micropython", "micropython"),
                          ("--no-arduino", "arduino"),
                          ("--no-markdown", "markdown")):
            with self.subTest(flag=flag):
                out = self.tmp / fmt
                self.publish_a(out)
                result = self.generate(self.src_b, "--mermaid", flag, out=out)
                self.assertEqual(result.code, 0, result.stderr)
                self.assertEqual(result.codes(), ["N501"])
                self.assertFalse((out / OUTPUT_FILES[fmt]).exists())

    def test_hand_edited_output_is_kept_and_warned_about(self):
        self.publish_a()
        edited = self.out / self.MMD
        edited.write_text("my own diagram\n", encoding="utf-8")
        result = self.generate(self.src_b)
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["W501"])
        self.assertEqual(result.status["result"], "ok-with-warnings")
        self.assertEqual(edited.read_text(encoding="utf-8"), "my own diagram\n")

    def test_file_without_a_manifest_is_never_deleted(self):
        target = self.out / self.MMD
        target.parent.mkdir(parents=True)
        target.write_text("from some other tool\n", encoding="utf-8")
        result = self.generate(self.src_a)
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["W501"])
        self.assertEqual(
            target.read_text(encoding="utf-8"), "from some other tool\n",
        )

    def test_stale_warning_blocks_under_strict_and_changes_nothing(self):
        self.publish_a()
        (self.out / self.MMD).write_text("edited\n", encoding="utf-8")
        before = tree_digest(self.out)
        result = self.generate(self.src_b, "--strict")
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["W501"])
        self.assertEqual(result.status["outputs"], "unchanged")
        self.assertEqual(self.without_marker(tree_digest(self.out)), before)
        self.assert_no_working_files()

    def test_manifest_cannot_nominate_other_files_for_deletion(self):
        self.publish_a()
        inside = self.out / "firmware" / "docs" / "NOTES.md"
        inside.write_text("hand written\n", encoding="utf-8")
        outside = self.tmp / "outside.txt"
        outside.write_text("unrelated\n", encoding="utf-8")
        manifest_path = self.out / MANIFEST
        manifest = load_json(manifest_path)
        for rel, path in (("firmware/docs/NOTES.md", inside),
                          ("../outside.txt", outside)):
            manifest["files"][rel] = {
                "format": "markdown",
                "sha256": tree_digest(path.parent)[path.name],
            }
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        result = self.generate(self.src_b)
        self.assertEqual(result.code, 0, result.stderr)
        self.assertTrue(inside.exists())
        self.assertTrue(outside.exists())

    def test_unrelated_files_survive_success_and_failure(self):
        self.publish_a()
        keep = {
            "README.txt": "root note",
            "firmware/include/board.h": "#define BOARD 1\n",
            "firmware/micropython/main.py": "print('hi')\n",
            "pinmaps/custom.json": "{}",
            "firmware/src/app.c": "int main(void){return 0;}\n",
        }
        for rel, text in keep.items():
            path = self.out / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

        def check():
            for rel, text in keep.items():
                self.assertEqual(
                    (self.out / rel).read_text(encoding="utf-8"), text, rel,
                )

        self.assertEqual(self.generate(self.src_b).code, 0)
        check()
        failing = FailingReplace(lambda n: n == 3)
        with mock.patch.object(transaction, "_replace", failing):
            self.assertEqual(self.generate(self.src_a).code, 1)
        check()
        bad = self.csv("LED,NOT_A_PIN,RP2040,U1\n", name="bad.csv")
        self.assertEqual(self.generate(bad).code, 3)
        check()


class TestManifest(TransactionCase):
    def test_manifest_describes_exactly_the_published_set(self):
        digest = self.publish_a()
        manifest = load_json(self.out / MANIFEST)
        self.assertEqual(manifest["schema"], "pinmapgen-manifest/1")
        self.assertEqual(
            sorted(manifest["files"]), sorted(OUTPUT_FILES.values()),
        )
        for rel, info in manifest["files"].items():
            self.assertEqual(info["sha256"], digest[rel], rel)
        data = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(manifest["generation"]["id"], data["generation"]["id"])
        self.assertEqual(
            manifest["generator"]["version"], data["generated"]["version"],
        )

    def test_every_published_file_carries_the_same_generation_id(self):
        self.publish_a()
        generation = load_json(self.out / MANIFEST)["generation"]["id"]
        self.assertRegex(generation, r"^[0-9a-f]{16}$")
        for fmt, rel in OUTPUT_FILES.items():
            with self.subTest(fmt=fmt):
                self.assertIn(
                    generation, (self.out / rel).read_text(encoding="utf-8"),
                )

    def test_manifest_has_no_absolute_paths(self):
        self.publish_a()
        text = (self.out / MANIFEST).read_text(encoding="utf-8")
        self.assertNotIn(str(self.tmp), text)
        self.assertNotIn(str(self.tmp).replace("\\", "\\\\"), text)
        self.assertNotIn(self.tmp.as_posix(), text)


if __name__ == "__main__":
    unittest.main()
