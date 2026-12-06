#!/usr/bin/env python3
"""
PinmapGen CLI - Command Line Interface for generating pinmaps from Fusion Electronics exports.

Usage:
    python -m tools.pinmapgen.cli --sch|--csv --mcu rp2040 --mcu-ref U1 --out-root . [--mermaid]
    python -m tools.pinmapgen.cli --list-mcus
    python -m tools.pinmapgen.cli profiles list [--profile-dir DIR]
    python -m tools.pinmapgen.cli profiles check <name> [--profile-dir DIR]

Exit codes (a documented contract, see docs/diagnostics.md):
    0  outputs were generated and published
    1  fatal: the input, profile or output directory could not be processed
    2  usage: the command line itself was wrong
    3  validation: the pin map has errors (or, with --strict, warnings);
       no normal output was written
"""

import argparse
import contextlib
import json
import os
import sys
from pathlib import Path
from typing import Any, TextIO

# Import parser and MCU profile modules
from . import (
    bom_csv,
    eagle_sch,
    emit_arduino,
    emit_json,
    emit_markdown,
    emit_mermaid,
    emit_micropython,
    pin_build_datetime,
    unpin_build_datetime,
)
from .diagnostics import (
    EXIT_FATAL,
    EXIT_OK,
    EXIT_USAGE,
    EXIT_VALIDATION,
    DiagnosticCollector,
    PinmapGenError,
    Severity,
    render,
)
from .identity import check_identity
from .mcu_profiles import apply_diagnostics
from .naming import identifier_map
from .profile_registry import ProfileCollisionError, registry
from .profile_schema import ProfileValidationError
from .provenance import attach_provenance
from .transaction import (
    INVALID_DIR,
    OutputTransaction,
    existing_outputs,
    is_generator_path,
    recover_interrupted,
    write_failure_marker,
)

STATUS_PREFIX = "PINMAPGEN-STATUS:"
DIAGNOSTICS_SCHEMA = "pinmapgen-diagnostics/1"


def _harden_console() -> None:
    """Make printing safe on consoles with a narrow encoding.

    Net and pin names come from the schematic and may contain characters a
    legacy Windows code page cannot encode. Escaping them is better than
    dying with UnicodeEncodeError after the work is done.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(ValueError, OSError):
                reconfigure(errors="backslashreplace")


class _LogTee:
    """Duplicate a console stream into the --log-file handle.

    GUI front ends (the Fusion ULP in particular) cannot reliably capture
    console output, so the CLI mirrors everything it prints — status,
    warnings, errors — into a file they can read back and display.
    """

    def __init__(self, console: TextIO, log_handle: TextIO) -> None:
        self.console = console
        self._log = log_handle

    def write(self, text: str) -> int:
        # Log first: a console encoding error must not lose the log line.
        self._log.write(text)
        return self.console.write(text)

    def flush(self) -> None:
        self._log.flush()
        self.console.flush()

    def __getattr__(self, name: str) -> Any:
        # Delegate everything else (encoding, isatty, ...) to the console.
        return getattr(self.console, name)


def _install_log_tee(argv: list[str]) -> TextIO | None:
    """Mirror stdout/stderr to the file named by ``--log-file``, if given.

    Scans argv directly instead of waiting for argparse so that argparse's
    own error output (usage errors print and exit before parsing finishes)
    reaches the log as well. Returns the open log handle, or None when no
    --log-file was requested or the file could not be opened.
    """
    path_str = None
    for i, arg in enumerate(argv):
        if arg == "--log-file" and i + 1 < len(argv):
            path_str = argv[i + 1]
        elif arg.startswith("--log-file="):
            path_str = arg.split("=", 1)[1]
    if not path_str:
        return None

    log_path = Path(path_str)
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        # Held open for the whole run; closed in main()'s finally block.
        handle = log_path.open(  # noqa: SIM115
            "w", encoding="utf-8", errors="replace"
        )
    except OSError as exc:
        print(
            f"Warning: could not open log file {log_path}: {exc}",
            file=sys.stderr,
        )
        return None

    sys.stdout = _LogTee(sys.stdout, handle)
    sys.stderr = _LogTee(sys.stderr, handle)
    return handle


def _remove_log_tee(handle: TextIO) -> None:
    """Restore the real console streams and close the log file."""
    if isinstance(sys.stdout, _LogTee):
        sys.stdout = sys.stdout.console
    if isinstance(sys.stderr, _LogTee):
        sys.stderr = sys.stderr.console
    handle.close()


def _version_string() -> str:
    """The single package version — see ``tools.pinmapgen.__version__``."""
    from . import __version__

    return __version__


def parse_arguments() -> argparse.Namespace:
    """Parse command line arguments."""
    available = registry.list_profiles()

    parser = argparse.ArgumentParser(
        description="Generate pinmaps from Fusion Electronics exports",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m tools.pinmapgen.cli --csv hardware/exports/netlist.csv --mcu rp2040 --mcu-ref U1 --out-root .
  python -m tools.pinmapgen.cli --sch hardware/exports/project.sch --mcu rp2040 --mcu-ref U1 --out-root . --mermaid
  python -m tools.pinmapgen.cli --list-mcus
  python -m tools.pinmapgen.cli --csv netlist.csv --mcu my_mcu --mcu-ref U1 --profile-dir ./my_profiles

Subcommands:
  profiles list [--profile-dir DIR]         table of available MCU profiles
  profiles check <name> [--profile-dir DIR] validate and inspect one profile

Exit status:
  0  outputs generated      1  fatal error (input/profile/output directory)
  2  command-line usage     3  validation failed - no normal output written
        """,
    )

    # Input source (mutually exclusive) — not required when --list-mcus
    input_group = parser.add_mutually_exclusive_group(required=False)
    input_group.add_argument("--csv", type=Path, help="CSV netlist export file")
    input_group.add_argument("--sch", type=Path, help="EAGLE schematic file (.sch)")

    # MCU configuration
    parser.add_argument(
        "--mcu",
        help=(
            "MCU profile name. Built-in profiles: "
            + ", ".join(available)
            + ". Use --list-mcus to see all available."
        ),
    )
    parser.add_argument(
        "--mcu-ref", help="MCU reference designator (e.g., U1)"
    )

    # Profile discovery
    parser.add_argument(
        "--profile-dir",
        type=Path,
        help="Additional directory containing custom TOML MCU profiles",
    )
    parser.add_argument(
        "--list-mcus",
        action="store_true",
        help="List all available MCU profiles and exit",
    )

    # Output configuration
    parser.add_argument(
        "--out-root",
        type=Path,
        default=Path(),
        help="Output root directory (default: current directory)",
    )
    parser.add_argument(
        "--mermaid", action="store_true", help="Generate Mermaid diagram files"
    )
    # Output selection: pinmap.json (the canonical data) is always
    # written; the firmware/doc formats can be skipped individually.
    parser.add_argument(
        "--no-micropython",
        action="store_true",
        help="Skip the MicroPython module (pinmap_micropython.py)",
    )
    parser.add_argument(
        "--no-arduino",
        action="store_true",
        help="Skip the Arduino header (pinmap_arduino.h)",
    )
    parser.add_argument(
        "--no-markdown",
        action="store_true",
        help="Skip the Markdown pinout documentation (PINOUT.md)",
    )

    # Optional flags
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="Enable verbose output"
    )
    # Failure policy. Errors always stop the run; these two flags move the
    # line in opposite directions and therefore cannot be combined.
    policy = parser.add_mutually_exclusive_group()
    policy.add_argument(
        "--strict",
        action="store_true",
        help=(
            "Treat warnings as blocking too: exit with status 3 and write "
            "no output if the run produced any WARNING. (Errors block "
            "with or without this flag.) Recommended for CI."
        ),
    )
    policy.add_argument(
        "--allow-errors",
        action="store_true",
        help=(
            "Debugging aid: when the pin map has errors, still write the "
            "files - into <out-root>/pinmapgen-invalid/, each labelled "
            "INVALID and unusable as firmware input - and exit with "
            "status 3. Never replaces valid outputs; never overrides a "
            "fatal error."
        ),
    )
    parser.add_argument(
        "--allow-numeric-pins",
        action="store_true",
        help=(
            "Accept a bare number in the pin column as a logical GPIO "
            "number (4 -> GP4 / GPIO4) on MCU families that number their "
            "GPIOs. Off by default because a bare number is far more "
            "often a package pad, which is not a GPIO number."
        ),
    )
    parser.add_argument(
        "--ignore-pin",
        action="append",
        default=[],
        metavar="NAME",
        help=(
            "Exclude this MCU symbol pin from the pin map (repeatable). "
            "NAME is one whole pin name; there are no wildcards. Only a "
            "pin PinmapGen does not recognise can be excluded: a request "
            "to leave out a GPIO is refused with an error. Every use is "
            "recorded and counted in the summary."
        ),
    )
    parser.add_argument(
        "--diagnostics-file",
        type=Path,
        metavar="PATH",
        help=(
            "Write a machine-readable JSON report of the run (result, "
            "exit code, counts, every diagnostic) to this file - on "
            "success and on failure."
        ),
    )
    parser.add_argument(
        "--reproducible",
        action="store_true",
        help="Produce reproducible output (fixed timestamps)",
    )
    # The tee itself is installed in main() by scanning argv before argparse
    # runs (see _install_log_tee); this entry documents the flag and keeps
    # argparse from rejecting it.
    parser.add_argument(
        "--log-file",
        type=Path,
        help=(
            "Mirror all console output (status, warnings, errors) to this "
            "file. The Fusion ULP passes this so it can display the run's "
            "diagnostics afterwards."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {_version_string()}",
    )

    args = parser.parse_args()

    # Register user profile directory before validation.
    if args.profile_dir:
        try:
            registry.add_profile_dir(args.profile_dir)
        except FileNotFoundError as exc:
            parser.error(str(exc))

    # Handle --list-mcus early.
    if args.list_mcus:
        sys.exit(_print_profile_list())

    # When not listing, --csv/--sch, --mcu, and --mcu-ref are required.
    if not args.csv and not args.sch:
        parser.error("one of --csv or --sch is required")
    if not args.mcu:
        parser.error("--mcu is required")
    if not args.mcu_ref:
        parser.error("--mcu-ref is required")
    for name in args.ignore_pin:
        if not name.strip():
            parser.error("--ignore-pin needs a pin name")
        if any(ch in name for ch in "*?"):
            parser.error(
                f"--ignore-pin {name}: wildcards are not supported; give "
                "each pin name in full with its own --ignore-pin"
            )

    return args


def _print_profile_list() -> int:
    """Print a formatted table of all registered profiles.

    Used by both ``--list-mcus`` and the ``profiles list`` subcommand.
    Returns an exit code: 0, or 1 when any profile failed to parse.
    """
    profiles = registry.list_profiles()
    if not profiles:
        print("No MCU profiles found.")
        return 0

    print(
        f"{'Name':<16} {'Display':<16} {'Family':<8} "
        f"{'Source':<8} {'Schema':<8} Description"
    )
    print("-" * 88)
    broken = 0
    for name in profiles:
        # One malformed TOML must not take down the whole listing - show
        # it as broken (with the file named) and keep going.
        try:
            info = registry.get_profile_info(name)
        except ValueError as exc:
            print(f"{name:<16} [BROKEN] {exc}")
            broken += 1
            continue
        sv = info.get("schema_version")
        sv_str = str(sv) if sv is not None else "-"
        print(
            f"{info['name']:<16} "
            f"{info.get('display_name', ''):<16} "
            f"{info.get('family', ''):<8} "
            f"{info['source']:<8} "
            f"{sv_str:<8} "
            f"{info.get('description', '')}"
        )
    return 1 if broken else 0


def _selected_formats(args: argparse.Namespace) -> list[str]:
    """Output formats this run writes; pinmap.json is always one of them."""
    formats = ["json"]
    if not args.no_micropython:
        formats.append("micropython")
    if not args.no_arduino:
        formats.append("arduino")
    if not args.no_markdown:
        formats.append("markdown")
    if args.mermaid:
        formats.append("mermaid")
    return formats


_EMITTERS = {
    "json": emit_json.emit_json,
    "micropython": emit_micropython.emit_micropython,
    "arduino": emit_arduino.emit_arduino_header,
    "markdown": emit_markdown.emit_markdown_docs,
    "mermaid": emit_mermaid.emit_mermaid_diagram,
}


class _Run:
    """What one generation did; everything the user is told comes from here."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        source = args.csv or args.sch
        self.source: Path = source
        self.source_format = "csv" if args.csv else "eagle-sch"
        self.collector = DiagnosticCollector(
            mcu=args.mcu.lower(), mcu_ref=args.mcu_ref,
            source_file=source.name,
        )
        self.canonical: dict[str, Any] | None = None
        self.outputs = "none"  # none | published | invalid-artifacts
        self.files: list[str] = []
        self.removed: list[str] = []
        self.output_root: Path = args.out_root

    def _say(self, text: str = "") -> None:
        if self.args.verbose:
            print(text)

    # -- Pipeline ------------------------------------------------------

    def execute(self) -> None:
        """Run the pipeline. FATAL conditions raise PinmapGenError."""
        args, collector = self.args, self.collector

        # First of all, undo a publication that an earlier run was killed
        # in the middle of - whatever happens to this run afterwards.
        recover_interrupted(args.out_root, collector)

        key = args.mcu.lower()
        if key not in registry:
            raise collector.fatal(
                "F008",
                f"Unknown MCU profile '{args.mcu}'. Available: "
                f"{', '.join(registry.list_profiles())}",
                stage="profile",
                hint="Run with --list-mcus, or add a profile directory "
                     "with --profile-dir.",
            )
        try:
            profile = registry.get_profile(key)
        except (
            ProfileValidationError, ProfileCollisionError, ValueError, OSError,
        ) as exc:
            raise collector.fatal(
                "F009", f"MCU profile '{args.mcu}' could not be loaded: {exc}",
                stage="profile",
            ) from exc

        if args.csv:
            self._say(f"Parsing CSV file: {args.csv}")
            connections = bom_csv.read_connections(
                args.csv, args.mcu_ref, collector,
            )
        else:
            self._say(f"Parsing EAGLE schematic: {args.sch}")
            connections = eagle_sch.read_connections(
                args.sch, args.mcu_ref, collector,
            )
        self._say(
            f"Found {len(connections)} connection(s) on {args.mcu_ref}"
        )

        # Does the input agree that this part is the profile's device?
        mcu_identity = check_identity(
            key, args.mcu_ref, connections, collector,
        )

        self._say(f"Normalizing pins for {args.mcu}")
        canonical = profile.create_canonical_pinmap(
            connections=connections,
            collector=collector,
            allow_numeric_pins=args.allow_numeric_pins,
            ignore_pins=tuple(args.ignore_pin),
        )
        canonical["metadata"]["mcu_identity"] = mcu_identity
        # Record the MCU reference designator so it appears in pinmap.json
        # and role metadata instead of "UNKNOWN".
        canonical["mcu_ref"] = args.mcu_ref
        self.canonical = canonical
        self._describe(canonical)

        # The emitters rename identifiers that are reserved (a net named
        # SPI or MOSI must not shadow language/core symbols) or that
        # collide after sanitization. Record each rename so nobody hunts
        # for a constant that was quietly renamed.
        _, rename_notes = identifier_map(canonical.get("pins", {}))
        for note in rename_notes:
            collector.add(
                "N301", note[0].upper() + note[1:] + ".", stage="naming",
            )

        formats = _selected_formats(args)
        if "arduino" in formats:
            emit_arduino.preflight_arduino(canonical, collector)
        if "micropython" in formats:
            emit_micropython.preflight_micropython(canonical, collector)

        has_errors = bool(collector.blocking(strict=False))
        blocked = bool(collector.blocking(strict=args.strict))
        if blocked and not (has_errors and args.allow_errors):
            apply_diagnostics(canonical, collector)
            return

        invalid = has_errors
        if invalid:
            status = "invalid"
        elif collector.count(Severity.WARNING):
            status = "ok-with-warnings"
        else:
            status = "ok"
        attach_provenance(
            canonical,
            source_path=self.source,
            source_format=self.source_format,
            profile=profile,
            options={
                "allow_errors": bool(invalid),
                "allow_numeric_pins": bool(args.allow_numeric_pins),
                "formats": formats,
                "ignore_pins": sorted(
                    {name.strip().upper() for name in args.ignore_pin}
                ),
            },
            valid=not invalid,
            status=status,
        )
        apply_diagnostics(canonical, collector)

        # Invalid artifacts never share a directory with valid outputs.
        self.output_root = (
            args.out_root / INVALID_DIR if invalid else args.out_root
        )
        self._say("Generating output files...")
        with OutputTransaction(self.output_root, collector) as txn:
            for fmt in formats:
                try:
                    _EMITTERS[fmt](canonical, txn.stage_path(fmt))
                except OSError as exc:
                    # Disk full, staging area not writable, ...: an
                    # environment problem, not a generator defect.
                    raise collector.fatal(
                        "F012",
                        f"Could not write the {fmt} output to the staging "
                        f"area: {exc}. Nothing was published; existing "
                        "outputs are unchanged.",
                        stage="output", output_format=fmt,
                    ) from exc
            txn.prepare(canonical["generation"]["id"])
            # Stale-file warnings found while preparing still count under
            # --strict: nothing has been published yet.
            if not invalid and collector.blocking(strict=args.strict):
                return
            txn.commit()
            self.files = list(txn.published)
            self.removed = list(txn.removed)
            self.outputs = "invalid-artifacts" if invalid else "published"
            for rel in self.files:
                self._say(f"  - {self.output_root / rel}")

    def _describe(self, canonical: dict[str, Any]) -> None:
        if not self.args.verbose:
            return
        metadata = canonical.get("metadata", {})
        print(f"  - Total nets: {metadata.get('total_nets', 0)}")
        print(f"  - Total pins: {metadata.get('total_pins', 0)}")
        diff_pairs = canonical.get("differential_pairs", [])
        if diff_pairs:
            print(f"  - Detected {len(diff_pairs)} differential pairs:")
            for pair in diff_pairs:
                print(f"    - {pair.get('positive')} / {pair.get('negative')}")
        special_pins = metadata.get("special_pins_used", [])
        if special_pins:
            print(f"  - Special pins used: {', '.join(special_pins)}")

    # -- Outcome -------------------------------------------------------

    def exit_code(self) -> int:
        collector = self.collector
        if collector.has_fatal:
            return EXIT_FATAL
        if self.outputs == "published":
            return EXIT_OK
        return EXIT_VALIDATION

    def result(self) -> str:
        code = self.exit_code()
        if code == EXIT_FATAL:
            return "fatal"
        if code == EXIT_VALIDATION:
            return "validation-failed"
        if self.collector.count(Severity.WARNING):
            return "ok-with-warnings"
        return "ok"


def _status_line(result: str, code: int, collector: DiagnosticCollector | None,
                 outputs: str) -> str:
    """The one machine-readable line front ends (ULP, watcher) key off."""
    counts = collector.counts() if collector is not None else {}
    return (
        f"{STATUS_PREFIX} result={result} exit={code} "
        f"fatal={counts.get('fatal', 0)} errors={counts.get('error', 0)} "
        f"warnings={counts.get('warning', 0)} "
        f"notices={counts.get('notice', 0)} outputs={outputs}"
    )


def _print_diagnostics(collector: DiagnosticCollector, verbose: bool) -> None:
    """NOTICE and above go to stderr; INFO only with --verbose (stdout)."""
    ordered = collector.sorted()
    cap = None if verbose else 10
    for line in render(ordered, min_severity=Severity.NOTICE, cap=cap):
        print(line, file=sys.stderr)
    if verbose:
        for line in render(
            ordered, min_severity=Severity.INFO, max_severity=Severity.INFO,
            cap=None,
        ):
            print(line)


def _write_diagnostics_file(
    path: Path | None, *, result: str, code: int, outputs: str,
    run: "_Run | None" = None,
) -> None:
    """Write the JSON run report requested with --diagnostics-file."""
    if path is None:
        return
    collector = run.collector if run is not None else None
    report: dict[str, Any] = {
        "schema": DIAGNOSTICS_SCHEMA,
        "generator": {"name": "PinmapGen", "version": _version_string()},
        "result": result,
        "exit_code": code,
        "counts": collector.counts() if collector is not None else {},
        "outputs": {"state": outputs, "files": [], "removed": []},
        "diagnostics": collector.to_list() if collector is not None else [],
    }
    if run is not None:
        report["strict"] = bool(run.args.strict)
        report["allow_errors"] = bool(run.args.allow_errors)
        report["outputs"]["files"] = sorted(run.files)
        report["outputs"]["removed"] = sorted(run.removed)
        if run.outputs == "invalid-artifacts":
            report["outputs"]["directory"] = INVALID_DIR
        generation = (run.canonical or {}).get("generation")
        if generation and run.outputs != "none":
            report["generation_id"] = generation["id"]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".tmp")
        with temp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(report, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temp, path)
    except OSError as exc:
        print(
            f"Warning: could not write diagnostics file {path}: {exc}",
            file=sys.stderr,
        )


def _scan_option(argv: list[str], name: str) -> str | None:
    """Value of ``--name VALUE`` / ``--name=VALUE`` without argparse."""
    value = None
    for i, arg in enumerate(argv):
        if arg == name and i + 1 < len(argv):
            value = argv[i + 1]
        elif arg.startswith(name + "="):
            value = arg.split("=", 1)[1]
    return value


def _reserved_path_conflict(
    option: str, value: Path | str | None, out_root: Path | str,
) -> str | None:
    """Message if ``option``'s path is a file PinmapGen itself writes."""
    if not value or not is_generator_path(value, out_root):
        return None
    return (
        f"{option} {value} names a file that PinmapGen itself writes in the "
        "output directory. Writing the log or report there would replace a "
        "generated file; choose a different path."
    )


def _usage_error(message: str) -> int:
    """Report a command-line error the way argparse does (exit status 2)."""
    print(f"pinmapgen: error: {message}", file=sys.stderr)
    print(_status_line("usage-error", EXIT_USAGE, None, "unchanged"))
    return EXIT_USAGE


def _finish(run: _Run) -> int:
    """Report the run - console, status line, marker, diagnostics file."""
    args, collector = run.args, run.collector
    code = run.exit_code()
    result = run.result()
    outputs = run.outputs if run.outputs != "none" else "unchanged"

    _print_diagnostics(collector, args.verbose)
    summary = collector.summary()
    accounting = (
        (run.canonical or {}).get("metadata", {}).get("accounting", {})
    )
    if accounting.get("ignored"):
        # Said on every run, whatever the diagnostic cap hid: the pin map
        # is smaller than the schematic because the user asked for it.
        print(
            f"Left out at your request (--ignore-pin): "
            f"{accounting['ignored']} connection(s) - listed as N203 "
            "above and as kind 'ignored' in pinmap.json.",
            file=sys.stderr,
        )
    stale = existing_outputs(args.out_root)
    prefix = "\n" if args.verbose else ""
    # F014: publication failed AND the rollback failed, so "the old files
    # are untouched" would be false.
    mixed = "F014" in collector.codes()
    if mixed:
        outputs = "inconsistent"

    if code == EXIT_OK:
        if summary:
            print(
                f"{prefix}Pinmap files generated with {summary} - "
                "review the messages above"
            )
        elif args.verbose:
            print("\nPinmap generation completed successfully!")
        else:
            print("Pinmap files generated successfully")
        if existing_outputs(args.out_root / INVALID_DIR):
            # Kept on purpose (nothing is deleted automatically), so say
            # that they are an earlier run's and not this result.
            print(
                f"Note: {args.out_root / INVALID_DIR} still holds INVALID "
                "artifacts from an earlier --allow-errors run. They are "
                "not part of this result; delete that folder when you no "
                "longer need it."
            )
    else:
        if run.outputs == "invalid-artifacts":
            print(
                f"{prefix}Validation FAILED ({summary}). INVALID artifacts "
                f"were written to {run.output_root} for inspection only "
                "(--allow-errors); they are marked invalid and must not "
                "be used to build firmware.",
                file=sys.stderr,
            )
        elif code == EXIT_VALIDATION:
            reason = (
                "warnings are blocking under --strict"
                if not collector.blocking(strict=False)
                else "the pin map has errors"
            )
            print(
                f"{prefix}Validation FAILED ({summary}): {reason}. "
                "No output files were written.",
                file=sys.stderr,
            )
        elif mixed:
            print(
                f"{prefix}PinmapGen stopped on a fatal error while "
                f"publishing. The files under {args.out_root} may be a MIX "
                "of two runs - do not use them until PinmapGen has run "
                "successfully again.",
                file=sys.stderr,
            )
        else:
            print(
                f"{prefix}PinmapGen stopped on a fatal error. "
                "No output files were written.",
                file=sys.stderr,
            )
        if stale and not mixed:
            print(
                f"Existing files under {args.out_root} were left unchanged. "
                "They are from an EARLIER run and do NOT reflect this "
                "input.",
                file=sys.stderr,
            )
        write_failure_marker(
            args.out_root,
            [
                "PinmapGen: the most recent run FAILED and did not update "
                "the generated files.",
                "",
                f"Input:  {run.source.name}",
                f"MCU:    {args.mcu} ({args.mcu_ref})",
                f"Result: {result} (exit code {code})"
                + (f" - {summary}" if summary else ""),
                "",
                (
                    "Publishing was interrupted and could not be undone: the "
                    "pin map files in this output tree may be a MIX of two "
                    "runs. Do not use them."
                    if mixed else
                    "The pin map files in this output tree are from an "
                    "EARLIER run and do NOT reflect that input."
                ),
                "Run PinmapGen again and fix the reported problems; this "
                "file is removed by the next successful run.",
            ],
        )

    print(_status_line(result, code, collector, outputs))
    _write_diagnostics_file(
        args.diagnostics_file, result=result, code=code, outputs=outputs,
        run=run,
    )
    return code


def _profiles_main(argv: list[str]) -> int:
    """Handle the ``profiles`` subcommand (list / check).

    Returns an exit code (0 = success).
    """
    parser = argparse.ArgumentParser(
        prog="pinmapgen profiles",
        description="Profile management utilities",
    )
    parser.add_argument(
        "--profile-dir",
        type=Path,
        help="Additional directory containing custom TOML MCU profiles",
    )
    sub = parser.add_subparsers(dest="action")
    sub.required = True

    # --profile-dir is accepted both before and after the subcommand, so
    # the documented `profiles check <name> --profile-dir DIR` order works.
    list_p = sub.add_parser("list", help="List available MCU profiles")
    list_p.add_argument(
        "--profile-dir", type=Path, dest="profile_dir",
        default=argparse.SUPPRESS,
    )

    check_p = sub.add_parser("check", help="Validate and inspect a profile")
    check_p.add_argument("name", help="Profile name to check")
    check_p.add_argument(
        "--profile-dir", type=Path, dest="profile_dir",
        default=argparse.SUPPRESS,
    )

    args = parser.parse_args(argv)

    # Register user profile directory if provided.
    if args.profile_dir:
        try:
            registry.add_profile_dir(args.profile_dir)
        except FileNotFoundError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.action == "list":
        return _print_profile_list()
    if args.action == "check":
        return _profiles_check_cmd(args.name)
    return 1  # pragma: no cover


def _profiles_check_cmd(name: str) -> int:
    """Validate and summarise a single profile."""
    key = name.lower()
    if key not in registry:
        print(f"Error: Unknown profile '{name}'.", file=sys.stderr)
        available = registry.list_profiles()
        if available:
            print(
                f"Available: {', '.join(available)}", file=sys.stderr,
            )
        return 1

    try:
        info = registry.get_profile_info(key)
    except ValueError as exc:
        print(f"Validation FAILED: {exc}", file=sys.stderr)
        return 1
    print(f"Profile:         {info['name']}")
    print(f"Source:          {info['source']}")
    if info.get("path"):
        print(f"Path:            {info['path']}")
    if info.get("class"):
        print(f"Class:           {info['class']}")
    sv = info.get("schema_version")
    print(f"Schema version:  {sv if sv is not None else '-'}")
    print(f"Family:          {info.get('family', '') or '-'}")
    print(f"Display name:    {info.get('display_name', '') or '-'}")
    desc = info.get("description", "")
    if desc:
        print(f"Description:     {desc}")

    # Attempt full instantiation to catch validation / hydration errors.
    try:
        profile = registry.get_profile(key)
    except Exception as exc:
        print(f"\nValidation FAILED: {exc}", file=sys.stderr)
        return 1

    # Summary statistics.
    pin_count = len(profile.pins)
    peripheral_count = len(profile.peripherals)
    special_pins = [
        p.name for p in profile.pins.values()
        if p.special_function
    ]

    print(f"Pin count:       {pin_count}")
    print(f"Peripherals:     {peripheral_count}")
    if special_pins:
        print(f"Special pins:    {len(special_pins)} ({', '.join(special_pins)})")

    # If TOML, report validation warnings from the loader.
    if hasattr(profile, "validation_warnings") and profile.validation_warnings:
        print(f"\nWarnings ({len(profile.validation_warnings)}):")
        for w in profile.validation_warnings:
            print(f"  - {w}")
    else:
        print("\nValidation OK — no warnings.")

    return 0


def main() -> None:
    """Main CLI entry point."""
    _harden_console()
    # The log file is opened (and truncated) before anything else runs, so
    # a log path that names a generated file has to be refused first.
    if not (len(sys.argv) > 1 and sys.argv[1] == "profiles"):
        conflict = _reserved_path_conflict(
            "--log-file", _scan_option(sys.argv, "--log-file"),
            _scan_option(sys.argv, "--out-root") or ".",
        )
        if conflict:
            sys.exit(_usage_error(conflict))
    # Install the --log-file tee before anything can print, and tear it
    # down (restoring the real streams, flushing the file) on every exit
    # path, including sys.exit() and KeyboardInterrupt.
    log_handle = _install_log_tee(sys.argv)
    try:
        code = _run_cli()
    finally:
        if log_handle is not None:
            _remove_log_tee(log_handle)
    if code:
        sys.exit(code)


def _run_cli() -> int:
    """Parse arguments and run one generation. Returns the exit code."""
    # Check for ``profiles`` subcommand before normal argparse.
    if len(sys.argv) > 1 and sys.argv[1] == "profiles":
        return _profiles_main(sys.argv[2:])

    try:
        args = parse_arguments()
    except SystemExit as exc:
        # argparse reports usage errors itself and exits with status 2.
        # Front ends still get the status line and the report file.
        if exc.code not in (0, None):
            code = exc.code if isinstance(exc.code, int) else EXIT_USAGE
            print(_status_line("usage-error", code, None, "unchanged"))
            report = _scan_option(sys.argv, "--diagnostics-file")
            _write_diagnostics_file(
                Path(report) if report else None,
                result="usage-error", code=code, outputs="unchanged",
            )
        raise

    conflict = _reserved_path_conflict(
        "--diagnostics-file", args.diagnostics_file, args.out_root,
    )
    if conflict:
        return _usage_error(conflict)

    if args.verbose:
        print("PinmapGen - Fusion Electronics to Firmware Bridge")
        print(f"MCU: {args.mcu} (ref: {args.mcu_ref})")
        print(f"Output root: {args.out_root}")
        print()

    # Enable reproducible builds. A pre-existing valid value is honored
    # (that's the SOURCE_DATE_EPOCH convention), but a garbage one is
    # replaced rather than left to poison the run.
    if args.reproducible:
        existing = os.environ.get("SOURCE_DATE_EPOCH")
        if existing is None or not existing.strip().lstrip("-").isdigit():
            os.environ["SOURCE_DATE_EPOCH"] = "0"

    run = _Run(args)
    pin_build_datetime()
    try:
        run.execute()
    except PinmapGenError:
        pass  # already recorded on the collector as a FATAL diagnostic
    except KeyboardInterrupt:
        run.collector.add(
            "F099", "Operation cancelled by user.", stage="cli",
        )
    except Exception as exc:
        run.collector.add(
            "F099",
            f"Internal error ({type(exc).__name__}): {exc}",
            stage="cli",
            hint="This is a PinmapGen defect - please report it. Rerun "
                 "with --verbose for a traceback.",
        )
        if args.verbose:
            import traceback

            traceback.print_exc()
    finally:
        unpin_build_datetime()
    return _finish(run)


if __name__ == "__main__":
    main()
