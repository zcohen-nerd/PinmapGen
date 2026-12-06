"""
BOM CSV Parser for PinmapGen.

Reads CSV netlist exports into :class:`~.connections.Connection` records.

The parser is tolerant of *dialect* (header spelling and order, comma /
semicolon / tab delimiters, UTF-8 with or without BOM, CRLF) but never of
*damage*: a record that cannot be read exactly is reported as a structured
ERROR diagnostic and blocks generation. Nothing is skipped silently and
nothing is repaired by guessing.

Logical pin identifiers (``Pin`` / ``Pin Name``) are kept strictly apart
from physical package pads (``Pad`` / ``Pin Number``). A pad column is
carried along as provenance only; a file that offers nothing but a pad
column is rejected.
"""

from __future__ import annotations

import csv
import io
import re
import sys
from pathlib import Path
from typing import Any

from .connections import Connection
from .diagnostics import DiagnosticCollector, PinmapGenError, render

_STAGE = "input"

# Columns the parser needs. Component and Pad are carried when present.
_REQUIRED_COLUMNS = ("Net", "Pin", "RefDes")
_ALL_COLUMNS = ("Net", "Pin", "Component", "RefDes", "Pad")

# Accepted header spellings, matched after lowercasing and collapsing
# whitespace/underscores. "Pin" is the LOGICAL pin (the symbol's pin
# name); "Pad" is the PHYSICAL package pad and is never used as a pin.
_HEADER_ALIASES = {
    "net": "Net",
    "net name": "Net",
    "netname": "Net",
    "signal": "Net",
    "signal name": "Net",
    "pin": "Pin",
    "pin name": "Pin",
    "pinname": "Pin",
    "pad": "Pad",
    "pad name": "Pad",
    "pad number": "Pad",
    "pad no": "Pad",
    "pin number": "Pad",
    "pin no": "Pad",
    "pin num": "Pad",
    "package pin": "Pad",
    "refdes": "RefDes",
    "ref des": "RefDes",
    "ref": "RefDes",
    "reference": "RefDes",
    "reference designator": "RefDes",
    "designator": "RefDes",
    "component": "Component",
    "component name": "Component",
    "part": "Component",
    "part name": "Component",
    "device": "Component",
}

_SEP_PREAMBLE_RE = re.compile(r"sep=(.)\s*", re.IGNORECASE)


def _normalize_refdes(value: str) -> str:
    """Normalize reference designator for stable comparisons."""
    return value.strip().upper()


def _normalize_header(header: str) -> str:
    """Lowercase a header and collapse whitespace/underscores."""
    return re.sub(r"[\s_]+", " ", header.strip().strip('"').lower())


def _sniff_delimiter(header_line: str) -> str:
    """Pick the delimiter from the header line: comma, semicolon, or tab.

    Counting candidates in the header line is deterministic, unlike
    ``csv.Sniffer``. Ties resolve in the fixed order comma, semicolon, tab.
    """
    counts = {d: header_line.count(d) for d in (",", ";", "\t")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] > 0 else ","


def _decode(raw: bytes, path: Path, collector: DiagnosticCollector) -> str:
    """Decode the file. Only encodings that announce themselves are read.

    UTF-8 (with or without BOM) is the contract. UTF-16 is accepted only
    when the file starts with a byte-order mark, because the BOM states
    the encoding explicitly. Everything else is rejected: guessing a
    legacy code page would silently corrupt net names.
    """
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = raw.decode("utf-16")
        except UnicodeDecodeError:
            text = None
        if text is not None:
            collector.add(
                "N101",
                "File is UTF-16 (identified by its byte-order mark, as "
                "written by Excel's 'Unicode Text' export); decoded as "
                "UTF-16.",
                stage=_STAGE,
            )
            return text
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise collector.fatal(
            "F002",
            f"CSV file encoding error: {path} - expected UTF-8.",
            stage=_STAGE,
            hint="In Excel, save as 'CSV UTF-8'; from other tools, "
                 "re-export with UTF-8 encoding. Legacy code pages are "
                 "not guessed.",
        ) from None
    if "\x00" in text:
        # NUL bytes are valid UTF-8 but never part of a netlist: this is
        # what UTF-16/UTF-32 text without a byte-order mark looks like.
        raise collector.fatal(
            "F002",
            f"CSV file encoding error: {path} contains NUL bytes - "
            "expected UTF-8. It is probably UTF-16 saved without a "
            "byte-order mark.",
            stage=_STAGE,
            hint="Re-export the file with UTF-8 encoding.",
        )
    return text


def _read_rows(
    csv_path: Path | str,
    collector: DiagnosticCollector,
    mcu_ref: str | None = None,
) -> list[dict[str, Any]]:
    """Parse the CSV into row dicts, recording every problem.

    Each returned row has the keys Net, Pin, Component, RefDes, Pad and
    ``line`` (1-based line where the record starts). FATAL conditions
    (the file cannot be interpreted at all) raise
    :class:`PinmapGenError`; damaged records are ERROR diagnostics.
    """
    csv_path = Path(csv_path)
    if not csv_path.exists():
        raise collector.fatal(
            "F001", f"CSV file not found: {csv_path}", stage=_STAGE,
        )
    try:
        raw = csv_path.read_bytes()
    except OSError as exc:
        raise collector.fatal(
            "F002", f"Cannot read CSV file {csv_path}: {exc}", stage=_STAGE,
        ) from exc

    text = _decode(raw, csv_path, collector)

    # Explicit Excel delimiter preamble ("sep=;" on the first line).
    delimiter: str | None = None
    line_offset = 0
    first_line, _, rest = text.partition("\n")
    sep_match = _SEP_PREAMBLE_RE.fullmatch(first_line.rstrip("\r"))
    if sep_match:
        delimiter = sep_match.group(1)
        text = rest
        line_offset = 1
        collector.add(
            "N101",
            f"Honoured the explicit 'sep={delimiter}' delimiter preamble "
            "on line 1.",
            stage=_STAGE, line=1,
        )

    if delimiter is None:
        first_content = next(
            (ln for ln in text.splitlines() if ln.strip()), "",
        )
        delimiter = _sniff_delimiter(first_content)

    # The csv module must see the original stream (newline="") so quoted
    # fields that span lines are read as one field instead of being cut
    # at the line break and silently re-joined.
    reader = csv.reader(
        io.StringIO(text, newline=""), delimiter=delimiter, strict=True,
    )

    header: list[str] | None = None
    column_of: dict[int, str] = {}
    rows: list[dict[str, Any]] = []
    normalized_ref = _normalize_refdes(mcu_ref) if mcu_ref else None

    while True:
        start_line = reader.line_num + 1 + line_offset
        try:
            raw_row = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            end_line = reader.line_num + line_offset
            collector.add(
                "E101",
                f"Malformed CSV quoting in the record starting at line "
                f"{start_line} ({exc}). Nothing from line {start_line} "
                f"to line {end_line} could be read, and any records "
                "after it were not processed.",
                stage=_STAGE, line=start_line,
                hint="Look for an unbalanced double quote; quote the "
                     "whole field and double any quote inside it.",
            )
            break

        if not any(cell.strip() for cell in raw_row):
            continue  # blank line: harmless

        if header is None:
            header = [cell.strip() for cell in raw_row]
            column_of = _map_header(header, csv_path, collector)
            continue

        row = _read_record(
            raw_row, header, column_of, start_line,
            reader.line_num + line_offset, delimiter, normalized_ref,
            collector,
        )
        if row is not None:
            rows.append(row)

    if header is None:
        raise collector.fatal(
            "F003", "CSV file contains no valid data rows", stage=_STAGE,
            hint="The file is empty. Expected a header row with Net, Pin "
                 "and RefDes columns followed by one row per connection.",
        )
    return rows


def _map_header(
    header: list[str], csv_path: Path, collector: DiagnosticCollector,
) -> dict[int, str]:
    """Map column index -> canonical column name, refusing ambiguity."""
    column_of: dict[int, str] = {}
    seen: dict[str, list[str]] = {}
    for i, cell in enumerate(header):
        canonical = _HEADER_ALIASES.get(_normalize_header(cell))
        if canonical:
            column_of[i] = canonical
            seen.setdefault(canonical, []).append(cell)

    duplicated = {k: v for k, v in seen.items() if len(v) > 1}
    if duplicated:
        detail = "; ".join(
            f"{canonical}: {', '.join(repr(c) for c in cells)}"
            for canonical, cells in sorted(duplicated.items())
        )
        raise collector.fatal(
            "F004",
            f"CSV header is ambiguous - more than one column maps to the "
            f"same field ({detail}).",
            stage=_STAGE, line=None,
            hint="Keep exactly one column per field. 'Pin'/'Pin Name' "
                 "is the logical pin; 'Pad'/'Pin Number' is the physical "
                 "package pad.",
        )

    present = set(column_of.values())
    if "Pin" not in present and "Pad" in present:
        pad_header = seen["Pad"][0]
        raise collector.fatal(
            "F005",
            f"CSV has only a physical pad column ('{pad_header}') and no "
            "logical pin-name column. Package pad numbers are not GPIO "
            "numbers and are never interpreted as pins.",
            stage=_STAGE,
            hint="Export the symbol's pin NAME in a column called 'Pin' "
                 "(the Fusion ULP does this). If that column really "
                 "holds logical GPIO numbers, rename it to 'Pin' and run "
                 "with --allow-numeric-pins.",
        )

    missing = [c for c in _REQUIRED_COLUMNS if c not in present]
    if missing:
        raise collector.fatal(
            "F003",
            f"CSV is missing required column(s): {', '.join(missing)}. "
            f"Found columns: {', '.join(header) or '(none)'}. "
            "Headers are matched case-insensitively, and common aliases "
            "are accepted (e.g. 'Designator' for RefDes, 'Net Name' for "
            "Net); the Component and Pad columns are optional.",
            stage=_STAGE,
        )
    return column_of


def _read_record(
    raw_row: list[str],
    header: list[str],
    column_of: dict[int, str],
    start_line: int,
    end_line: int,
    delimiter: str,
    normalized_ref: str | None,
    collector: DiagnosticCollector,
) -> dict[str, Any] | None:
    """Validate one data record. Returns ``None`` when it is not usable."""
    extra = raw_row[len(header):]
    if any(cell.strip() for cell in extra):
        collector.add(
            "E102",
            f"Record has more fields than the header ({len(raw_row)} vs "
            f"{len(header)}), so its columns cannot be trusted: "
            f"{delimiter.join(raw_row)!r}.",
            stage=_STAGE, line=start_line,
            hint=f"An unquoted '{delimiter}' inside a value shifts the "
                 "fields - put the value in double quotes.",
        )
        return None

    row: dict[str, Any] = dict.fromkeys(_ALL_COLUMNS, "")
    for i, canonical in column_of.items():
        row[canonical] = raw_row[i].strip() if i < len(raw_row) else ""
    row["line"] = start_line

    # Identifiers cannot contain line breaks. A quoted field that spans
    # lines in an identifier column is either a real (unsupported) name
    # or the trace of a stray quote that swallowed following rows; both
    # must be reported, never flattened into a different identifier.
    broken = [
        f for f in _REQUIRED_COLUMNS if "\n" in row[f] or "\r" in row[f]
    ]
    if broken:
        span = (
            f"lines {start_line}-{end_line}" if end_line > start_line
            else f"line {start_line}"
        )
        collector.add(
            "E104",
            f"The {', '.join(broken)} field of the record at {span} "
            "contains a line break. Net, pin and reference names cannot "
            "span lines; a stray double quote may have swallowed the "
            f"following row(s): {row[broken[0]]!r}.",
            stage=_STAGE, line=start_line,
        )
        return None

    empty = [f for f in _REQUIRED_COLUMNS if not row[f]]
    if not empty:
        return row

    # A pin with a reference but no net is an unconnected pin: harmless.
    if empty == ["Net"]:
        collector.add(
            "I101",
            f"Pin '{row['Pin']}' of {row['RefDes']} has no net "
            "(unconnected) - nothing to map.",
            stage=_STAGE, line=start_line, raw_pin=row["Pin"],
        )
        return None

    # A damaged row that names a *different* part cannot affect the
    # selected MCU's pin map; say so and move on.
    ref = _normalize_refdes(row["RefDes"])
    if normalized_ref and ref and ref != normalized_ref:
        collector.add(
            "N102",
            f"Skipped an incomplete row for {row['RefDes']} (empty "
            f"{', '.join(empty)}); it does not belong to the selected "
            "MCU.",
            stage=_STAGE, line=start_line,
        )
        return None

    collector.add(
        "E103",
        f"Record is missing required field(s) {', '.join(empty)}: "
        f"{delimiter.join(raw_row)!r}. The connection it describes "
        "cannot be mapped.",
        stage=_STAGE, line=start_line,
        net=row["Net"] or None, raw_pin=row["Pin"] or None,
    )
    return None


def _format_available_refs(rows: list[dict[str, Any]], limit: int = 12) -> str:
    """Summarize the reference designators a CSV actually contains."""
    refs = sorted({_normalize_refdes(r["RefDes"]) for r in rows if r["RefDes"]})
    if not refs:
        return ""
    shown = ", ".join(refs[:limit])
    if len(refs) > limit:
        shown += f", ... ({len(refs)} total)"
    return shown


def read_connections(
    csv_path: Path | str, mcu_ref: str, collector: DiagnosticCollector,
) -> list[Connection]:
    """Read every connection of ``mcu_ref`` from a CSV netlist.

    This is the pipeline entry point. Raises :class:`PinmapGenError` for
    FATAL conditions; damaged records are recorded on ``collector`` as
    ERROR diagnostics and the remaining connections are still returned so
    that one run reports every problem.
    """
    rows = _read_rows(csv_path, collector, mcu_ref)
    wanted = _normalize_refdes(mcu_ref)
    connections = [
        Connection(
            net=row["Net"], pin=row["Pin"], refdes=row["RefDes"],
            pad=row["Pad"], line=row["line"],
            identity=(
                (("Component column", row["Component"]),)
                if (row.get("Component") or "").strip() else ()
            ),
        )
        for row in rows
        if _normalize_refdes(row["RefDes"]) == wanted
    ]
    if not connections and not collector.blocking():
        msg = f"No entries found for MCU reference '{mcu_ref}'"
        available = _format_available_refs(rows)
        if available:
            msg += f". Reference designators in this file: {available}"
        raise collector.fatal("F010", msg, stage=_STAGE)
    return connections


# ---------------------------------------------------------------------------
# Library-compatible entry points (pre-0.6 API). They run on the same parser
# and diagnostic model; problems are printed to stderr and, where the old
# API raised ``ValueError``/``FileNotFoundError``, it still does.
# ---------------------------------------------------------------------------


def _legacy_raise(exc: PinmapGenError) -> None:
    if exc.diagnostic.code == "F001":
        raise FileNotFoundError(str(exc)) from None
    raise ValueError(exc.diagnostic.format()) from None


def parse_csv(
    csv_path: Path | str, collector: DiagnosticCollector | None = None,
) -> list[dict[str, Any]]:
    """
    Parse CSV netlist export.

    Returns the readable rows as dictionaries with the keys Net, Pin,
    Component, RefDes and Pad (plus ``line``). Damaged records are
    reported - on ``collector`` when one is given, otherwise on stderr -
    and are not returned.

    Raises:
        FileNotFoundError: If CSV file doesn't exist
        ValueError: If the file cannot be interpreted as a netlist CSV
    """
    own = collector is None
    if collector is None:
        collector = DiagnosticCollector()
    try:
        rows = _read_rows(csv_path, collector)
    except PinmapGenError as exc:
        _legacy_raise(exc)
    if own:
        for line in render(collector.sorted()):
            print(line, file=sys.stderr)
    if not rows:
        msg = "CSV file contains no valid data rows"
        raise ValueError(msg)
    return rows


def extract_nets(
    csv_data: list[dict[str, Any]], mcu_ref: str | None = None
) -> dict[str, list[str]]:
    """
    Extract net to pin mappings from CSV data.

    Args:
        csv_data: Parsed CSV data
        mcu_ref: Optional MCU reference to filter for. If None, processes all entries.

    Returns:
        Dictionary mapping net names to pin lists
    """
    net_to_pins: dict[str, list[str]] = {}
    normalized_ref = _normalize_refdes(mcu_ref) if mcu_ref else None

    for row in csv_data:
        if normalized_ref and _normalize_refdes(row["RefDes"]) != normalized_ref:
            continue
        pins = net_to_pins.setdefault(row["Net"], [])
        if row["Pin"] not in pins:
            pins.append(row["Pin"])

    return net_to_pins


def get_mcu_nets(csv_path: Path | str, mcu_ref: str) -> dict[str, list[str]]:
    """
    Convenience function to parse CSV and extract nets for a specific MCU.

    Returns:
        Dictionary mapping net names to raw pin lists for the specified MCU
    """
    csv_data = parse_csv(csv_path)
    net_map = extract_nets(csv_data, mcu_ref)
    if not net_map:
        msg = f"No entries found for MCU reference '{mcu_ref}'"
        available = _format_available_refs(csv_data)
        if available:
            msg += f". Reference designators in this file: {available}"
        raise ValueError(msg)
    return net_map
