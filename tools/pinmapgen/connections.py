"""The connection record passed from the input parsers to the profile.

A :class:`Connection` is one "this MCU pin is on this net" statement as it
appears in the source file. It keeps the *logical* pin identifier (the
schematic symbol's pin name) apart from the *physical* package pad, which
is carried only as provenance and is never interpreted as a GPIO number.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Connection:
    """One MCU pin-to-net connection read from the input."""

    net: str
    pin: str  # logical pin identifier exactly as written in the source
    refdes: str = ""
    pad: str = ""  # physical package pad; provenance only
    line: int | None = None  # 1-based source line where the record starts
    # What the source says the part is, as (source, text) pairs - the CSV
    # Component column, or an EAGLE part's deviceset and value. Used only
    # to check the choice of profile (see identity.py); never to map a pin.
    identity: tuple[tuple[str, str], ...] = ()


def nets_to_connections(nets: dict[str, list[str]]) -> list[Connection]:
    """Adapt the legacy ``{net: [pins]}`` mapping to connection records."""
    return [
        Connection(net=net, pin=pin)
        for net, pins in nets.items()
        for pin in pins
    ]


def connections_to_nets(connections: list[Connection]) -> dict[str, list[str]]:
    """Collapse connections to the legacy ``{net: [raw pins]}`` mapping."""
    nets: dict[str, list[str]] = {}
    for conn in connections:
        pins = nets.setdefault(conn.net, [])
        if conn.pin not in pins:
            pins.append(conn.pin)
    return nets


_NUM_RE = re.compile(r"(\d+)")


def natural_key(text: str) -> tuple:
    """Sort key that orders ``GP2`` before ``GP10`` and is total.

    Used everywhere an ordering is emitted so that output never depends on
    input row order or on the interpreter's hash seed.
    """
    parts = _NUM_RE.split(text)
    return tuple(
        (1, int(p), "") if p.isdigit() else (0, 0, p.upper())
        for p in parts
    ) + ((2, 0, text),)
