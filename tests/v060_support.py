"""Shared helpers for the 0.6.0 data-integrity regression tests.

Not a test module (the name does not match ``test_*.py``).
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

from tools.pinmapgen import cli
from tools.pinmapgen.profile_registry import registry

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "v060"

OUTPUT_FILES = {
    "json": "pinmaps/pinmap.json",
    "micropython": "firmware/micropython/pinmap_micropython.py",
    "arduino": "firmware/include/pinmap_arduino.h",
    "markdown": "firmware/docs/PINOUT.md",
    "mermaid": "firmware/docs/pinout.mmd",
}
MANIFEST = "pinmaps/pinmap.manifest.json"
MARKER = "pinmaps/LAST_RUN_FAILED.txt"


@dataclass
class CliResult:
    code: int
    stdout: str
    stderr: str

    @property
    def status(self) -> dict[str, str]:
        """Fields of the PINMAPGEN-STATUS line."""
        for line in reversed(self.stdout.splitlines()):
            if line.startswith("PINMAPGEN-STATUS:"):
                return dict(
                    part.split("=", 1) for part in line.split()[1:]
                )
        return {}

    def codes(self) -> list[str]:
        """Diagnostic codes printed on stderr, in print order."""
        found = []
        for line in self.stderr.splitlines():
            head = line.split("]", 1)[0]
            if "[" in head and head.split(" [")[0] in (
                "FATAL", "ERROR", "WARNING", "NOTICE",
            ):
                found.append(head.split("[", 1)[1])
        return found


def run_cli(*args: str | os.PathLike) -> CliResult:
    """Run the CLI in this process and capture exit code and streams."""
    argv = ["pinmapgen", *[str(a) for a in args]]
    stdout, stderr = io.StringIO(), io.StringIO()
    saved_argv = sys.argv
    saved_env = os.environ.get("SOURCE_DATE_EPOCH")
    # A real run is its own process. In-process, a --profile-dir would stay
    # in the shared registry and leak into later tests (pointing at a
    # temporary directory that no longer exists), so restore it afterwards.
    saved_registry = (dict(registry._entries), dict(registry._instances))
    code = 0
    try:
        sys.argv = argv
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                cli.main()
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else (
                    0 if exc.code is None else 1
                )
    finally:
        sys.argv = saved_argv
        registry._entries.clear()
        registry._entries.update(saved_registry[0])
        registry._instances.clear()
        registry._instances.update(saved_registry[1])
        if saved_env is None:
            os.environ.pop("SOURCE_DATE_EPOCH", None)
        else:
            os.environ["SOURCE_DATE_EPOCH"] = saved_env
    return CliResult(code, stdout.getvalue(), stderr.getvalue())


def run_cli_subprocess(
    *args: str | os.PathLike, env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    """Run the CLI in a fresh interpreter (for environment-dependent cases)."""
    full_env = dict(os.environ)
    full_env.update(env or {})
    return subprocess.run(
        [sys.executable, "-m", "tools.pinmapgen.cli", *[str(a) for a in args]],
        check=False, capture_output=True, cwd=REPO_ROOT, env=full_env,
    )


def tree_digest(root: Path) -> dict[str, str]:
    """``{relative path: sha256}`` for every file under ``root``."""
    out: dict[str, str] = {}
    if not root.exists():
        return out
    for path in sorted(root.rglob("*")):
        if path.is_file():
            out[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return out


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class TempDirTestCase(unittest.TestCase):
    """Gives each test a private directory, removed afterwards."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="pinmapgen-test-"))
        self.addCleanup(self._cleanup)
        self.out = self.tmp / "out"

    def _cleanup(self) -> None:
        def _force(func, path, _exc):
            os.chmod(path, 0o700)
            func(path)

        shutil.rmtree(self.tmp, onerror=_force)

    def write(self, name: str, text: str, *, encoding: str = "utf-8") -> Path:
        path = self.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding=encoding, newline="") as handle:
            handle.write(text)
        return path

    def csv(self, body: str, *, header: str = "Net,Pin,Component,RefDes",
            name: str = "netlist.csv") -> Path:
        return self.write(name, header + "\n" + body)

    def generate(self, source: Path, *extra: str, mcu: str = "rp2040",
                 ref: str = "U1", out: Path | None = None) -> CliResult:
        flag = "--sch" if source.suffix.lower() == ".sch" else "--csv"
        return run_cli(
            flag, source, "--mcu", mcu, "--mcu-ref", ref,
            "--out-root", out or self.out, *extra,
        )
