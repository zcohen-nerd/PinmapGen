"""Transactional publication of one generation's output files.

The files of one run (``pinmap.json``, the firmware modules, the docs) are
a *set*: a header from one schematic revision next to a JSON from another
is worse than no output at all. Replacing each file atomically is not
enough for that, so a run is published as one transaction:

1. **Lock** the output root (``.pinmapgen.lock``) so two runs cannot
   interleave.
2. **Recover** a run that was interrupted mid-publication, using the
   journal it left behind, so the directory is back at its last complete
   generation.
3. **Stage** every file under ``.pinmapgen-txn/stage`` - nothing in the
   real output tree is touched while files are being generated.
4. **Prepare**: verify the staged files (they parse / compile and all
   carry the same generation id), check that every destination can be
   replaced, and work out which previously generated files are now stale.
5. **Commit**: move each existing destination to a backup, move the
   staged file into place, and publish the manifest last. If any step
   fails, everything already moved is put back and the run fails; the
   previous generation is left exactly as it was.

Ownership: a file is only ever removed when the manifest written by an
earlier run (``pinmaps/pinmap.manifest.json``) lists it *and* its content
still matches the recorded digest. Anything else - files the user edited,
files from before manifests existed, unrelated files - is left alone and
reported. The output directory itself is never deleted or emptied.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from . import __version__, get_build_datetime
from .diagnostics import DiagnosticCollector, PinmapGenError
from .provenance import MANIFEST_SCHEMA, sha256_bytes, sha256_file

_STAGE = "output"

LOCK_NAME = ".pinmapgen.lock"
WORK_DIR = ".pinmapgen-txn"
MANIFEST_REL = "pinmaps/pinmap.manifest.json"
FAILURE_MARKER_REL = "pinmaps/LAST_RUN_FAILED.txt"
INVALID_DIR = "pinmapgen-invalid"

# Every path the generator can write, relative to the output root. Stale
# detection, recovery and removal are confined to exactly these paths, so a
# damaged or hand-edited manifest/journal can never point them elsewhere.
OUTPUTS: dict[str, str] = {
    "json": "pinmaps/pinmap.json",
    "micropython": "firmware/micropython/pinmap_micropython.py",
    "arduino": "firmware/include/pinmap_arduino.h",
    "markdown": "firmware/docs/PINOUT.md",
    "mermaid": "firmware/docs/pinout.mmd",
}
_FORMAT_BY_REL = {rel: fmt for fmt, rel in OUTPUTS.items()}
_FORMAT_FLAG = {
    "micropython": "--no-micropython",
    "arduino": "--no-arduino",
    "markdown": "--no-markdown",
    "mermaid": "--mermaid",
}

# A lock older than this is treated as abandoned even when its process
# cannot be checked.
STALE_LOCK_SECONDS = 15 * 60
_LOCK_WAIT_SECONDS = 3.0

# Indirection so tests can inject a failure at an exact publication step.
_replace = os.replace


def _pid_alive(pid: int) -> bool | None:
    """Whether a process exists. ``None`` when it cannot be determined."""
    if pid <= 0:
        return None
    if sys.platform == "win32":
        # os.kill(pid, 0) would *terminate* the process on Windows.
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.OpenProcess.argtypes = (
                wintypes.DWORD, wintypes.BOOL, wintypes.DWORD,
            )
            kernel32.GetExitCodeProcess.argtypes = (
                wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD),
            )
            kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
            query_limited = 0x1000
            handle = kernel32.OpenProcess(query_limited, False, pid)
            if not handle:
                # 87 = ERROR_INVALID_PARAMETER: no such process.
                return False if ctypes.get_last_error() == 87 else None
            try:
                code = wintypes.DWORD()
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return None
                return code.value == 259  # STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except (OSError, AttributeError, ImportError):
            return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


def is_generator_path(path: Path | str, out_root: Path | str) -> bool:
    """Whether ``path`` is a file PinmapGen itself writes under ``out_root``.

    Used to refuse a ``--log-file`` or ``--diagnostics-file`` that would
    overwrite a generated file (or be overwritten by one) and so leave an
    output set that looks complete but is not.
    """
    def key(candidate: Path) -> str:
        return os.path.normcase(str(candidate.resolve()))

    target = Path(path)
    root = Path(out_root)
    for base in (root, root / INVALID_DIR):
        owned = [
            *(base / rel for rel in OUTPUTS.values()),
            base / MANIFEST_REL, base / FAILURE_MARKER_REL, base / LOCK_NAME,
        ]
        if key(target) in {key(item) for item in owned}:
            return True
        work = key(base / WORK_DIR)
        if key(target) == work or key(target).startswith(work + os.sep):
            return True
    return False


def existing_outputs(out_root: Path | str) -> list[str]:
    """Generator output files currently present under ``out_root``."""
    root = Path(out_root)
    return [rel for rel in OUTPUTS.values() if (root / rel).is_file()]


def write_failure_marker(out_root: Path | str, lines: list[str]) -> Path | None:
    """Leave a note beside outputs that a failed run did *not* refresh.

    Written only when older output files exist (otherwise there is nothing
    that could be mistaken for the result of this run). Best effort.
    """
    root = Path(out_root)
    if not existing_outputs(root):
        return None
    marker = root / FAILURE_MARKER_REL
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("\n".join(lines) + "\n", encoding="utf-8",
                          newline="\n")
    except OSError:
        return None
    return marker


def clear_failure_marker(out_root: Path | str) -> None:
    with contextlib.suppress(OSError):
        (Path(out_root) / FAILURE_MARKER_REL).unlink()


# Text of the marker while files are being moved into place. A run that is
# killed outright cannot report anything afterwards, so the warning has to
# be on disk *before* the first file changes.
_IN_PROGRESS_LINES = (
    "PinmapGen: a run started publishing to this output tree and did not "
    "finish.",
    "",
    "It was interrupted, or it is still running. Until PinmapGen has run "
    "successfully again, the pin map files in this output tree may be a "
    "MIX of two runs. Do not use them.",
    "Run PinmapGen again: it first restores the last complete set of "
    "files and then generates a new one; this file is removed by the next "
    "successful run.",
)


def recover_interrupted(
    out_root: Path | str, collector: DiagnosticCollector,
) -> None:
    """Roll back a publication that an earlier run did not finish, if any.

    Called at the start of every run, before the input is even read: a run
    that goes on to fail validation never opens a transaction of its own,
    and must not leave the half-replaced files of a killed run in place
    (let alone describe them as "from an earlier run"). Does nothing unless
    a journal is present. Raises F013 if another run holds the lock - the
    journal then belongs to a publication that is still in progress - and
    F014 if the journal cannot be read or the restore fails.
    """
    root = Path(out_root)
    if not (root / WORK_DIR / "journal.json").is_file():
        return
    with OutputTransaction(root, collector):
        pass  # begin() takes the lock and recovers; close() cleans up


class OutputTransaction:
    """Stage, verify and publish one generation under ``out_root``.

    Use as a context manager; leaving the block always releases the lock
    and removes the private working directory.
    """

    def __init__(
        self, out_root: Path | str, collector: DiagnosticCollector,
    ) -> None:
        self.root = Path(out_root)
        self.collector = collector
        self._work = self.root / WORK_DIR
        self._stage = self._work / "stage"
        self._backup = self._work / "backup"
        self._journal = self._work / "journal.json"
        self._lock = self.root / LOCK_NAME
        self._locked = False
        self._keep_work = False
        self._staged: dict[str, str] = {}  # rel -> format
        self._stale: list[str] = []  # owned, unmodified, no longer wanted
        self._prepared = False
        self.published: list[str] = []
        self.removed: list[str] = []

    # -- Context management --------------------------------------------

    def __enter__(self) -> OutputTransaction:
        self.begin()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _fatal(self, code: str, message: str, **details: Any) -> PinmapGenError:
        return self.collector.fatal(code, message, stage=_STAGE, **details)

    def begin(self) -> None:
        """Lock the output root, recover an interrupted run, open staging."""
        try:
            self.root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise self._fatal(
                "F011", f"Cannot create output directory {self.root}: {exc}",
            ) from exc
        if not self.root.is_dir():
            raise self._fatal(
                "F011", f"Output root {self.root} is not a directory.",
            )
        self._acquire_lock()
        try:
            self._recover()
            self._remove_work_dir()
            self._stage.mkdir(parents=True)
        except PinmapGenError:
            self.close()
            raise
        except OSError as exc:
            self.close()
            raise self._fatal(
                "F011",
                f"Cannot prepare the staging area in {self.root}: {exc}",
            ) from exc

    def close(self) -> None:
        """Remove the working directory and release the lock."""
        if not self._keep_work:
            try:
                self._remove_work_dir()
            except OSError as exc:
                self.collector.add(
                    "N504",
                    f"The temporary directory {self._work} could not be "
                    f"removed ({exc}). It is safe to delete; the next run "
                    "will also remove it.",
                    stage=_STAGE,
                )
        if self._locked:
            with contextlib.suppress(OSError):
                self._lock.unlink()
            self._locked = False

    # -- Lock ----------------------------------------------------------

    def _acquire_lock(self) -> None:
        deadline = time.monotonic() + _LOCK_WAIT_SECONDS
        while True:
            try:
                fd = os.open(
                    self._lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                )
            except FileExistsError:
                if self._clear_stale_lock():
                    continue
                if time.monotonic() >= deadline:
                    raise self._fatal(
                        "F013",
                        f"Another PinmapGen run is writing to {self.root} "
                        f"(lock file {LOCK_NAME}).",
                        hint="Wait for it to finish. If no other run is "
                             f"active, delete {self._lock.name} and retry.",
                    ) from None
                time.sleep(0.1)
                continue
            except OSError as exc:
                raise self._fatal(
                    "F011",
                    f"Output directory {self.root} is not writable: {exc}",
                ) from exc
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"pid": os.getpid(), "created": time.time()}, handle)
            self._locked = True
            return

    def _clear_stale_lock(self) -> bool:
        """Remove an abandoned lock. Returns True when it was removed."""
        try:
            age = time.time() - self._lock.stat().st_mtime
        except OSError:
            return True  # vanished between the two calls: just retry
        owner_alive: bool | None = None
        try:
            info = json.loads(self._lock.read_text(encoding="utf-8"))
            owner_alive = _pid_alive(int(info.get("pid", 0)))
        except (OSError, ValueError, TypeError, AttributeError):
            owner_alive = None
        if owner_alive is not False and age <= STALE_LOCK_SECONDS:
            return False
        try:
            self._lock.unlink()
        except FileNotFoundError:
            return True
        except OSError:
            return False
        reason = (
            "its process is no longer running" if owner_alive is False
            else f"it is {int(age // 60)} minutes old"
        )
        self.collector.add(
            "N503",
            f"Removed an abandoned lock file in {self.root} ({reason}).",
            stage=_STAGE,
        )
        return True

    # -- Working directory ---------------------------------------------

    def _remove_work_dir(self) -> None:
        """Delete the generator's private working directory (only that)."""
        work = self._work
        if work.name != WORK_DIR or not work.exists():
            return
        for current, dirs, files in os.walk(work, topdown=False):
            for name in files:
                target = Path(current) / name
                with contextlib.suppress(OSError):
                    target.chmod(0o600)
                target.unlink()
            for name in dirs:
                (Path(current) / name).rmdir()
        work.rmdir()

    def _known(self, rel: str) -> bool:
        return rel == MANIFEST_REL or rel in _FORMAT_BY_REL

    # -- Recovery ------------------------------------------------------

    def _recover(self) -> None:
        """Roll back a publication that a previous run did not finish."""
        if not self._journal.is_file():
            return
        try:
            journal = json.loads(self._journal.read_text(encoding="utf-8"))
            entries = list(journal["entries"])
            committed = bool(journal.get("committed"))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self._keep_work = True
            raise self._fatal(
                "F014",
                f"A previous run was interrupted while publishing to "
                f"{self.root}, and its journal cannot be read ({exc}). The "
                "output files may be a mix of two generations.",
                hint=f"Inspect {self._work / 'backup'} (it holds the "
                     "previous files), restore them by hand if needed, "
                     f"then delete {self._work}.",
            ) from exc
        if committed:
            # Everything was in place; only the cleanup was missed.
            clear_failure_marker(self.root)
            return
        try:
            for entry in reversed(entries):
                rel = str(entry.get("rel", ""))
                if not self._known(rel):
                    continue
                dest = self.root / rel
                backup = self._backup / rel
                if backup.is_file():
                    if dest.exists():
                        dest.unlink()
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    _replace(backup, dest)
                elif not entry.get("had_previous") and dest.is_file():
                    # Placed by the interrupted run; there was no file
                    # here before it started.
                    dest.unlink()
        except OSError as exc:
            self._keep_work = True
            raise self._fatal(
                "F014",
                f"A previous run was interrupted while publishing to "
                f"{self.root}, and restoring its backup failed: {exc}. The "
                "output files may be a mix of two generations.",
                hint=f"Close programs using the output files and retry, or "
                     f"restore the files from {self._work / 'backup'}.",
            ) from exc
        # The tree is a complete set again; the interrupted run's warning
        # no longer applies. (If this run fails, the CLI writes its own.)
        clear_failure_marker(self.root)
        self.collector.add(
            "N502",
            f"A previous PinmapGen run was interrupted while publishing to "
            f"{self.root}. Its partial changes were rolled back to the last "
            "complete set of outputs before this run started.",
            stage=_STAGE,
        )

    # -- Staging -------------------------------------------------------

    def stage_path(self, output_format: str) -> Path:
        """Where the emitter for ``output_format`` must write its file."""
        rel = OUTPUTS[output_format]
        self._staged[rel] = output_format
        return self._stage / rel

    def destination(self, output_format: str) -> Path:
        return self.root / OUTPUTS[output_format]

    def _verify_staged(self, generation_id: str) -> None:
        for rel, fmt in self._staged.items():
            path = self._stage / rel
            problem = None
            try:
                text = path.read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                problem = f"cannot be read back: {exc}"
            else:
                if not text.strip():
                    problem = "is empty"
                elif fmt == "json":
                    try:
                        doc = json.loads(text)
                    except ValueError as exc:
                        problem = f"is not valid JSON: {exc}"
                    else:
                        found = doc.get("generation", {}).get("id")
                        if found != generation_id:
                            problem = "carries a different generation id"
                elif generation_id not in text:
                    problem = "does not carry this run's generation id"
                elif rel.endswith(".py"):
                    try:
                        compile(text, rel, "exec")
                    except (SyntaxError, ValueError) as exc:
                        problem = f"is not valid Python: {exc}"
            if problem:
                raise self._fatal(
                    "F012",
                    f"Generated file {rel} {problem}. Nothing was "
                    "published; existing outputs are unchanged.",
                    output_format=fmt,
                    hint="This is a PinmapGen defect - please report it "
                         "with the input file.",
                )

    def _check_destinations(self) -> None:
        for rel in [*self._staged, MANIFEST_REL, *self._stale]:
            dest = self.root / rel
            if dest.is_dir():
                raise self._fatal(
                    "F011",
                    f"Cannot write {dest}: a directory with that name is "
                    "in the way. Nothing was published.",
                    output_format=_FORMAT_BY_REL.get(rel),
                )
            if dest.exists():
                try:
                    with dest.open("r+b"):
                        pass
                except OSError as exc:
                    raise self._fatal(
                        "F011",
                        f"Cannot replace {dest}: {exc}. Nothing was "
                        "published; existing outputs are unchanged and do "
                        "not reflect this input.",
                        output_format=_FORMAT_BY_REL.get(rel),
                        hint="Clear the file's read-only attribute or "
                             "close the program that has it open.",
                    ) from exc
            else:
                parent = dest.parent
                while not parent.exists() and parent != parent.parent:
                    parent = parent.parent
                if not parent.is_dir() or not os.access(parent, os.W_OK):
                    raise self._fatal(
                        "F011",
                        f"Cannot create {dest}: {parent} is not a writable "
                        "directory. Nothing was published.",
                        output_format=_FORMAT_BY_REL.get(rel),
                    )

    def _previous_manifest(self) -> dict[str, dict[str, Any]]:
        """Files recorded by the manifest of the generation on disk."""
        try:
            doc = json.loads(
                (self.root / MANIFEST_REL).read_text(encoding="utf-8")
            )
            files = doc["files"]
            if doc.get("schema") != MANIFEST_SCHEMA or not isinstance(files, dict):
                return {}
        except (OSError, ValueError, KeyError, TypeError):
            return {}
        return {
            rel: info for rel, info in files.items()
            if rel in _FORMAT_BY_REL and isinstance(info, dict)
        }

    def _find_stale(self) -> None:
        """Classify generator outputs that this run does not write."""
        owned = self._previous_manifest()
        for fmt, rel in OUTPUTS.items():
            if rel in self._staged:
                continue
            path = self.root / rel
            if not path.is_file():
                continue
            record = owned.get(rel)
            try:
                unchanged = (
                    record is not None
                    and sha256_file(path) == record.get("sha256")
                )
            except OSError:
                unchanged = False
            if unchanged:
                # Removed as part of commit(); reported there (N501).
                self._stale.append(rel)
            else:
                why = (
                    "it was modified after PinmapGen wrote it"
                    if record is not None
                    else "no manifest records PinmapGen writing it"
                )
                self.collector.add(
                    "W501",
                    f"{rel} exists but is not written by this run, and "
                    f"{why}. It was left untouched and may not match the "
                    "current pin map.",
                    stage=_STAGE, output_format=fmt,
                    hint="Delete it, or generate that format again.",
                )

    def prepare(self, generation_id: str) -> None:
        """Verify the staged files and plan publication.

        Adds the stale-artifact diagnostics, so the caller can still decide
        (``--strict``) not to commit.
        """
        self._verify_staged(generation_id)
        self._find_stale()
        self._check_destinations()
        manifest = {
            "schema": MANIFEST_SCHEMA,
            "generator": {"name": "PinmapGen", "version": __version__},
            "generation": {
                "id": generation_id,
                "timestamp": get_build_datetime().isoformat(),
            },
            "files": {
                rel: {
                    "format": fmt,
                    "sha256": sha256_bytes((self._stage / rel).read_bytes()),
                }
                for rel, fmt in sorted(self._staged.items())
            },
        }
        manifest_path = self._stage / MANIFEST_REL
        try:
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            with manifest_path.open("w", encoding="utf-8", newline="\n") as f:
                json.dump(manifest, f, indent=2, sort_keys=True)
                f.write("\n")
        except OSError as exc:
            raise self._fatal(
                "F012", f"Cannot stage the output manifest: {exc}",
            ) from exc
        self._prepared = True

    # -- Publication ---------------------------------------------------

    def _mkdir_tracked(self, directory: Path, created: list[Path]) -> None:
        missing = []
        current = directory
        while not current.exists():
            missing.append(current)
            current = current.parent
        directory.mkdir(parents=True, exist_ok=True)
        created.extend(reversed(missing))

    def commit(self) -> None:
        """Publish the staged set, or leave the previous one untouched."""
        if not self._prepared:
            msg = "prepare() must be called before commit()"
            raise RuntimeError(msg)
        # Data files first, the manifest last: a manifest is only ever
        # visible next to the complete set it describes.
        replace_rels = [*sorted(self._staged), MANIFEST_REL]
        entries = [
            {"rel": rel, "action": "replace",
             "had_previous": (self.root / rel).exists()}
            for rel in replace_rels
        ] + [
            {"rel": rel, "action": "remove", "had_previous": True}
            for rel in sorted(self._stale)
        ]
        done: list[tuple[str, str]] = []
        created_dirs: list[Path] = []
        try:
            self._write_journal(entries, committed=False)
            self._mark_in_progress(created_dirs)
            for entry in entries:
                rel = entry["rel"]
                dest = self.root / rel
                if dest.exists():
                    backup = self._backup / rel
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    _replace(dest, backup)
                    done.append(("backup", rel))
                if entry["action"] == "replace":
                    self._mkdir_tracked(dest.parent, created_dirs)
                    _replace(self._stage / rel, dest)
                    done.append(("place", rel))
        except BaseException as exc:
            try:
                self._rollback(done, created_dirs)
            except OSError as rollback_exc:
                self._keep_work = True
                raise self._fatal(
                    "F014",
                    f"Publishing to {self.root} failed ({exc}) and the "
                    f"previous files could not all be restored "
                    f"({rollback_exc}). The output files may be a mix of "
                    "two generations.",
                    hint="Close programs using the output files and run "
                         "PinmapGen again: it will finish the restore "
                         f"from {self._work / 'backup'} before doing "
                         "anything else.",
                ) from exc
            with contextlib.suppress(OSError):
                self._journal.unlink()
            if not isinstance(exc, Exception):
                raise  # KeyboardInterrupt / SystemExit: restored, re-raise
            raise self._fatal(
                "F012",
                f"Publishing the output files to {self.root} failed: "
                f"{exc}. Every file was restored to the previous "
                "generation; none of this run's output was kept.",
                hint="Close programs that have the output files open and "
                     "check directory permissions.",
            ) from exc

        with contextlib.suppress(OSError):
            self._write_journal(entries, committed=True)
        self.published = [rel for rel in replace_rels if rel != MANIFEST_REL]
        self.removed = sorted(self._stale)
        for rel in self.removed:
            fmt = _FORMAT_BY_REL[rel]
            self.collector.add(
                "N501",
                f"Removed {rel}: it was generated by an earlier run and "
                f"is not part of this one ({_FORMAT_FLAG.get(fmt, fmt)} "
                "selection), so it could have been mistaken for current "
                "output.",
                stage=_STAGE, output_format=fmt,
            )
        clear_failure_marker(self.root)

    def _mark_in_progress(self, created_dirs: list[Path]) -> None:
        """Flag the tree as mid-publication (best effort).

        The marker is on disk before the first file moves and is removed
        when the last one is in place (or when everything has been put
        back). A process that is killed in between leaves it behind, next
        to the files it left half replaced.
        """
        marker = self.root / FAILURE_MARKER_REL
        with contextlib.suppress(OSError):
            self._mkdir_tracked(marker.parent, created_dirs)
            marker.write_text(
                "\n".join(_IN_PROGRESS_LINES) + "\n", encoding="utf-8",
                newline="\n",
            )

    def _write_journal(self, entries: list[dict[str, Any]], *,
                       committed: bool) -> None:
        temp = self._journal.with_suffix(".tmp")
        with temp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(
                {"schema": "pinmapgen-journal/1", "committed": committed,
                 "entries": entries},
                handle, indent=2,
            )
            handle.flush()
            with contextlib.suppress(OSError):
                os.fsync(handle.fileno())
        os.replace(temp, self._journal)

    def _rollback(
        self, done: list[tuple[str, str]], created_dirs: list[Path],
    ) -> None:
        for action, rel in reversed(done):
            dest = self.root / rel
            if action == "place":
                dest.unlink()
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                _replace(self._backup / rel, dest)
        # Every file is back: the in-progress warning no longer applies.
        # (Had a restore failed above, it would have stayed in place.)
        clear_failure_marker(self.root)
        # Directories this run created go away again if they are empty.
        for directory in reversed(created_dirs):
            with contextlib.suppress(OSError):
                directory.rmdir()
