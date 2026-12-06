"""
EAGLE Schematic Parser for PinmapGen.

Parses EAGLE ``.sch`` XML files with the standard library's expat parser
and extracts the nets connected to one part (the MCU).

Safety: entity declarations are refused outright. A genuine EAGLE file
declares ``<!DOCTYPE eagle SYSTEM "eagle.dtd">`` and nothing else; it never
defines entities, so an internal ``<!ENTITY ...>`` is either an
"entity-expansion" resource attack or a file this parser must not trust.
External DTDs and external entities are never fetched.

Hierarchy: only flat designs are supported. An MCU placed inside an EAGLE
module is rejected with an explicit diagnostic instead of being reported as
"no nets found".
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.parsers import expat

from .connections import Connection, connections_to_nets
from .diagnostics import DiagnosticCollector, PinmapGenError, render

_STAGE = "input"


class UnsafeXMLError(ValueError):
    """The document uses an XML construct this parser refuses to process."""


def _available_parts(root) -> str:
    """Summarize the part names (reference designators) in a schematic."""
    names = sorted({
        pinref.get("part")
        for pinref in root.iter("pinref")
        if pinref.get("part")
    } | {
        part.get("name")
        for part in root.iter("part")
        if part.get("name")
    })
    if not names:
        return ""
    shown = ", ".join(names[:12])
    if len(names) > 12:
        shown += f", ... ({len(names)} total)"
    return shown


def _normalize_refdes(value: str) -> str:
    """Normalize reference designator for stable comparisons."""
    return value.strip().upper()


def _safe_parse(data: bytes) -> tuple[ET.Element, dict[ET.Element, int]]:
    """Build an element tree with expat, refusing entity declarations.

    Returns the root element and a map of element -> source line.
    """
    builder = ET.TreeBuilder()
    lines: dict[ET.Element, int] = {}
    parser = expat.ParserCreate()
    # Never load an external DTD or external entities.
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)

    def _entity_decl(name, *_args):
        msg = (
            f"the document declares an XML entity ('{name}'); entity "
            "declarations are not part of the EAGLE format and are refused"
        )
        raise UnsafeXMLError(msg)

    def _start(tag, attrs):
        lines[builder.start(tag, attrs)] = parser.CurrentLineNumber

    parser.EntityDeclHandler = _entity_decl
    parser.UnparsedEntityDeclHandler = _entity_decl
    parser.ExternalEntityRefHandler = lambda *_a: 0  # abort, do not fetch
    parser.StartElementHandler = _start
    parser.EndElementHandler = builder.end
    parser.CharacterDataHandler = builder.data
    parser.Parse(data, True)
    return builder.close(), lines


def _load(
    sch_path: Path | str, collector: DiagnosticCollector,
) -> tuple[ET.Element, dict[ET.Element, int]]:
    sch_path = Path(sch_path)
    if not sch_path.exists():
        raise collector.fatal(
            "F001", f"Schematic file not found: {sch_path}", stage=_STAGE,
        )
    try:
        data = sch_path.read_bytes()
    except OSError as exc:
        raise collector.fatal(
            "F002", f"Cannot read schematic {sch_path}: {exc}", stage=_STAGE,
        ) from exc

    try:
        root, lines = _safe_parse(data)
    except UnsafeXMLError as exc:
        raise collector.fatal(
            "F006", f"Unsafe XML in {sch_path}: {exc}.", stage=_STAGE,
            hint="Re-save the schematic from EAGLE/Fusion; a genuine "
                 "export contains no <!ENTITY> declarations.",
        ) from exc
    except expat.ExpatError as exc:
        raise collector.fatal(
            "F003", f"Failed to parse XML in {sch_path}: {exc}",
            stage=_STAGE,
            hint="Binary EAGLE files (version 5 and earlier) are not "
                 "supported; re-save as XML from EAGLE 6+ or Fusion.",
        ) from exc
    except ET.ParseError as exc:  # TreeBuilder.close() on an empty tree
        raise collector.fatal(
            "F003", f"Failed to parse XML in {sch_path}: {exc}",
            stage=_STAGE,
        ) from exc

    if root.tag != "eagle":
        raise collector.fatal(
            "F003",
            f"File {sch_path} is not a valid EAGLE file "
            f"(root tag: {root.tag})",
            stage=_STAGE,
        )
    if root.find("drawing/schematic") is None:
        raise collector.fatal(
            "F003", f"File {sch_path} does not contain schematic data",
            stage=_STAGE,
        )
    return root, lines


def _module_report(root: ET.Element, normalized_ref: str) -> tuple[bool, list[str]]:
    """Return (design uses modules, modules that contain the MCU ref)."""
    schematic = root.find("drawing/schematic")
    modules = schematic.findall("modules/module") if schematic is not None else []
    has_instances = any(True for _ in root.iter("moduleinst"))
    containing = []
    for module in modules:
        names = {
            _normalize_refdes(p.get("name", ""))
            for p in module.iter("part")
        } | {
            _normalize_refdes(p.get("part", ""))
            for p in module.iter("pinref")
        }
        if normalized_ref in names:
            containing.append(module.get("name", "?"))
    return bool(modules) or has_instances, sorted(containing)


def _part_identity(
    schematic: ET.Element, normalized_ref: str,
) -> tuple[tuple[str, str], ...]:
    """What the top-level ``<part>`` element says the selected part is.

    The library device (``deviceset`` plus the variant in ``device``, the
    name the Fusion ULP exports as Component) and the part's ``value``.
    """
    found: dict[tuple[str, str], None] = {}
    for part in schematic.findall("parts/part"):
        if _normalize_refdes(part.get("name") or "") != normalized_ref:
            continue
        device = (
            (part.get("deviceset") or "") + (part.get("device") or "")
        ).strip()
        if device:
            found[("part deviceset", device)] = None
        value = (part.get("value") or "").strip()
        if value:
            found[("part value", value)] = None
    return tuple(found)


def _top_level_connections(
    root: ET.Element, lines: dict[ET.Element, int], normalized_ref: str,
    collector: DiagnosticCollector,
) -> list[Connection]:
    """Connections of the selected part on the top-level sheets.

    A pin reference that could belong to the selected part but lacks its
    net name, pin name or part name is an error (E106), exactly like the
    equivalent CSV row: the connection exists in the design and cannot be
    mapped, so it must not disappear without a message.
    """
    connections: list[Connection] = []
    schematic = root.find("drawing/schematic")
    if schematic is None:
        return connections
    identity = _part_identity(schematic, normalized_ref)
    for sheet in schematic.findall("sheets/sheet"):
        for net in sheet.findall("nets/net"):
            net_name = (net.get("name") or "").strip()
            for segment in net.findall("segment"):
                for pinref in segment.findall("pinref"):
                    part_ref = (pinref.get("part") or "").strip()
                    pin_name = (pinref.get("pin") or "").strip()
                    if part_ref and (
                        _normalize_refdes(part_ref) != normalized_ref
                    ):
                        continue  # another part: not our concern
                    missing = [
                        label for label, value in (
                            ("net name", net_name), ("pin name", pin_name),
                            ("part name", part_ref),
                        ) if not value
                    ]
                    if missing:
                        collector.add(
                            "E106",
                            "A pin reference in the schematic is missing "
                            f"its {' and '.join(missing)} (net "
                            f"{net_name or '?'!r}, part {part_ref or '?'!r}, "
                            f"pin {pin_name or '?'!r}). The connection it "
                            "describes cannot be mapped.",
                            stage=_STAGE, line=lines.get(pinref),
                            net=net_name or None, raw_pin=pin_name or None,
                            hint="The schematic file is damaged or was "
                                 "edited by hand; save it again from the "
                                 "ECAD tool.",
                        )
                        continue
                    connections.append(
                        Connection(
                            net=net_name, pin=pin_name, refdes=part_ref,
                            line=lines.get(pinref), identity=identity,
                        )
                    )
    return connections


def read_connections(
    sch_path: Path | str, mcu_ref: str, collector: DiagnosticCollector,
) -> list[Connection]:
    """Read every connection of ``mcu_ref`` from an EAGLE schematic.

    Pipeline entry point. Raises :class:`PinmapGenError` for FATAL
    conditions (unreadable, unsafe, hierarchical, reference not found).
    """
    root, lines = _load(sch_path, collector)
    normalized_ref = _normalize_refdes(mcu_ref)
    connections = _top_level_connections(
        root, lines, normalized_ref, collector,
    )
    uses_modules, containing = _module_report(root, normalized_ref)

    # The reference designator may also be written "INSTANCE:U1".
    hier_ref = ":" in mcu_ref
    if containing or (hier_ref and not connections):
        where = (
            f"module(s) {', '.join(containing)}" if containing
            else "a module instance"
        )
        raise collector.fatal(
            "F007",
            f"MCU reference '{mcu_ref}' is placed inside {where}. "
            "Hierarchical (modular) EAGLE designs are not supported: "
            "connectivity inside modules is not traversed, so the pin "
            "map would be incomplete.",
            stage=_STAGE,
            hint="Place the MCU on a top-level sheet, or export a flat "
                 "netlist CSV and use --csv.",
        )

    if not connections:
        msg = f"No nets found for MCU reference '{mcu_ref}' in schematic"
        available = _available_parts(root)
        if available:
            msg += f". Parts in this schematic: {available}"
        if uses_modules:
            msg += (
                ". The design uses modules; parts inside modules are "
                "not supported"
            )
        raise collector.fatal("F010", msg, stage=_STAGE)

    if uses_modules:
        collector.add(
            "N601",
            f"The schematic uses modules. Only top-level sheets were "
            f"read; '{mcu_ref}' is a top-level part, so its pin "
            "connections are complete, but nets inside modules were not "
            "traversed.",
            stage=_STAGE,
        )
    return connections


# ---------------------------------------------------------------------------
# Library-compatible entry points (pre-0.6 API).
# ---------------------------------------------------------------------------


def _report_to_stderr(collector: DiagnosticCollector) -> None:
    """These entry points have no collector of their own: print instead."""
    for line in render(collector.sorted()):
        print(line, file=sys.stderr)


def parse_schematic(sch_path: Path | str) -> ET.Element:
    """
    Parse EAGLE schematic XML file.

    Raises:
        FileNotFoundError: If schematic file doesn't exist
        ET.ParseError: If XML parsing fails
        ValueError: If file is not a valid EAGLE schematic, or is unsafe
    """
    collector = DiagnosticCollector()
    try:
        return _load(sch_path, collector)[0]
    except PinmapGenError as exc:
        if exc.diagnostic.code == "F001":
            raise FileNotFoundError(str(exc)) from None
        if isinstance(exc.__cause__, expat.ExpatError | ET.ParseError):
            raise ET.ParseError(str(exc)) from exc.__cause__
        raise ValueError(str(exc)) from None


def extract_nets_from_schematic(root: ET.Element, mcu_ref: str) -> dict[str, list[str]]:
    """
    Extract net to pin mappings from schematic XML (top-level sheets).

    Returns:
        Dictionary mapping net names to raw pin lists
    """
    collector = DiagnosticCollector()
    connections = _top_level_connections(
        root, {}, _normalize_refdes(mcu_ref), collector,
    )
    _report_to_stderr(collector)
    return connections_to_nets(connections)


def get_mcu_nets_from_schematic(
    sch_path: Path | str, mcu_ref: str
) -> dict[str, list[str]]:
    """
    Convenience function to parse EAGLE schematic and extract nets for a specific MCU.

    Returns:
        Dictionary mapping net names to raw pin lists for the specified MCU
    """
    collector = DiagnosticCollector()
    try:
        connections = read_connections(sch_path, mcu_ref, collector)
        _report_to_stderr(collector)
        return connections_to_nets(connections)
    except PinmapGenError as exc:
        if exc.diagnostic.code == "F001":
            raise FileNotFoundError(str(exc)) from None
        if isinstance(exc.__cause__, expat.ExpatError | ET.ParseError):
            raise ET.ParseError(str(exc)) from exc.__cause__
        raise ValueError(str(exc)) from None
