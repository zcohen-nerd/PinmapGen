"""Compare what the input says the selected part is with the MCU profile.

``--mcu`` names a profile and ``--mcu-ref`` names a part; nothing forces
the two to agree. The only independent evidence is the text the input
carries about the part: the ``Component`` column of a CSV netlist, or the
``deviceset`` and ``value`` of the part in an EAGLE schematic. That text
is free-form, so this module does the one thing that can be done
reliably: it looks for manufacturer part numbers.

- The text names the profile's device and nothing else: the choice is
  consistent with the input (``I203``).
- The text names a device that is definitely not the profile's - another
  supported MCU, or an MCU of another manufacturer's family - and does
  not name the profile's device: a definite mismatch (``E303``).
- The text names a related device PinmapGen has no profile for, or names
  several devices: uncertain (``W307``).
- There is no text, or it contains no part number this module knows
  (``U1``, ``MCU``, a board name): the identity was not established
  (``N302``). That is never treated as agreement.

Nothing is inferred from a reference designator, from pin names or from
net names, and a profile outside the table below is never matched.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .connections import Connection
    from .diagnostics import DiagnosticCollector

_STAGE = "profile"

# Rest of a part number: order codes, package and temperature suffixes.
_TAIL = r"[A-Z0-9]*(?:-[A-Z0-9]+)*"

# (pattern, manufacturer family, built-in profile or None, description).
# Order matters: the first pattern that matches at a position wins, so a
# specific device comes before the general pattern of its family.
# Sources for the device names: the manufacturers' data sheets listed in
# docs/releases/0.6.0/VERIFICATION_REPORT.md (vendor sources).
_RECOGNIZERS: tuple[tuple[str, str, str | None, str], ...] = (
    # Raspberry Pi. RP2354A/B are RP2350A/B with flash in the package and
    # the same pinout (RP2350 datasheet, "RP2354A and RP2354B").
    (r"RP2040(?!\d)" + _TAIL, "rp2", "rp2040", "an RP2040"),
    (r"RP235[04][AB]?(?![A-Z0-9])" + _TAIL, "rp2", "rp2350", "an RP2350"),
    (r"RP2\d{3}" + _TAIL, "rp2", None, "a Raspberry Pi RP2 device"),
    # Espressif. The original ESP32 chips are named ESP32-D0WD..., -D2WD,
    # -S0WD, -U4WDH and ESP32-PICO-... ("S0WD" is not the S-series). A
    # series letter and digit after ESP32 (S2, S3, C3, C6, H2, P4) names
    # a different chip family with a different pin set.
    (r"ESP32[-_ ]?(?:D0WD|D2WD|S0WD|U4WD|PICO)" + _TAIL, "esp", "esp32",
     "an ESP32"),
    (r"ESP32[-_ ]?S3" + _TAIL, "esp", "esp32s3", "an ESP32-S3"),
    (r"ESP32[-_ ]?C3" + _TAIL, "esp", "esp32c3", "an ESP32-C3"),
    (r"ESP32[-_]?[SCHP]\d" + _TAIL, "esp", None,
     "an ESP32-family device"),
    (r"ESP32" + _TAIL, "esp", "esp32", "an ESP32"),
    # The ESP8266/ESP8285 is not an ESP32 of any kind: its own family, so
    # that it is a definite mismatch for every ESP32 profile.
    (r"ESP82(?:66|85)" + _TAIL, "esp8266", None, "an ESP8266"),
    # STMicroelectronics.
    (r"STM32G0" + _TAIL, "stm32", "stm32g0", "an STM32G0"),
    (r"STM32F411(?!\d)" + _TAIL, "stm32", "stm32f411", "an STM32F411"),
    (r"STM32H743(?!\d)" + _TAIL, "stm32", "stm32h743", "an STM32H743"),
    (r"STM32[A-Z]{1,2}\d" + _TAIL, "stm32", None, "an STM32 device"),
    # Microchip AVR. The ATmega328 and ATmega328P share one data sheet and
    # one pinout (DS40002061B); the ATmega328PB is a different device.
    (r"ATMEGA328PB" + _TAIL, "avr", None, "an ATmega328PB"),
    (r"ATMEGA328P?(?![A-Z0-9])" + _TAIL, "avr", "atmega328p",
     "an ATmega328P"),
    (r"ATMEGA2560V?(?![A-Z0-9])" + _TAIL, "avr", "atmega2560",
     "an ATmega2560"),
    (r"AT(?:MEGA|TINY)\d+" + _TAIL, "avr", None, "an AVR device"),
    # Microchip SAM.
    (r"(?:AT)?SAMD21" + _TAIL, "sam", "atsamd21", "a SAM D21"),
    (r"(?:AT)?SAMD51" + _TAIL, "sam", "atsamd51", "a SAM D51"),
    (r"(?:AT)?SAM[A-Z]\d{2}" + _TAIL, "sam", None, "a SAM device"),
    (r"ATSAM\d[A-Z]\d" + _TAIL, "sam", None, "a SAM device"),
    # Nordic Semiconductor.
    (r"NRF52840(?!\d)" + _TAIL, "nrf", "nrf52840", "an nRF52840"),
    (r"NRF(?:5|9)\d[A-Z0-9]{2}" + _TAIL, "nrf", None, "an nRF device"),
)

_COMPILED = tuple(
    (re.compile(r"(?<![A-Z0-9])" + pattern), family, profile, what)
    for pattern, family, profile, what in _RECOGNIZERS
)

# Manufacturer family of each built-in profile.
_PROFILE_FAMILY = {
    profile: family
    for _pattern, family, profile, _what in _RECOGNIZERS
    if profile is not None
}

# Status values written to pinmap.json (metadata.mcu_identity.status).
MATCHED = "matched"
MISMATCH = "mismatch"
UNCERTAIN = "uncertain"
NOT_ESTABLISHED = "not-established"


@dataclass(frozen=True)
class Mention:
    """A manufacturer part number found in the identity text."""

    text: str  # as written in the input
    family: str
    profile: str | None  # built-in profile for this device, if there is one
    what: str  # "an ESP32-S3"


def find_mentions(text: str) -> list[Mention]:
    """Part numbers of known MCU families in ``text``, left to right."""
    upper = text.upper()
    found: list[Mention] = []
    position = 0
    while position < len(upper):
        best = None
        for regex, family, profile, what in _COMPILED:
            match = regex.match(upper, position)
            if match:
                best = (match, family, profile, what)
                break
        if best is None:
            position += 1
            continue
        match, family, profile, what = best
        found.append(
            Mention(text[match.start():match.end()], family, profile, what)
        )
        position = max(match.end(), position + 1)
    return found


def identity_evidence(connections: list[Connection]) -> list[tuple[str, str]]:
    """Distinct ``(source, text)`` pairs the input gives for the part."""
    seen: dict[tuple[str, str], None] = {}
    for conn in connections:
        for source, text in conn.identity:
            cleaned = text.strip()
            if cleaned:
                seen[(source, cleaned)] = None
    return sorted(seen)


def _quote(evidence: list[tuple[str, str]]) -> str:
    return " and ".join(f"'{text}' ({source})" for source, text in evidence)


def _named(mention: Mention, evidence: list[tuple[str, str]]) -> str:
    """"an ESP32", plus the part number when it is not the whole text."""
    if any(text == mention.text for _source, text in evidence):
        return mention.what
    return f"{mention.what} ('{mention.text}')"


def check_identity(
    profile_name: str,
    mcu_ref: str,
    connections: list[Connection],
    collector: DiagnosticCollector,
) -> dict[str, Any]:
    """Record how the input's component text relates to the profile.

    Returns the ``metadata.mcu_identity`` object for pinmap.json. Exactly
    one diagnostic is recorded (E303, W307, N302 or I203).
    """
    profile = profile_name.lower()
    evidence = identity_evidence(connections)
    result: dict[str, Any] = {
        "evidence": [
            {"source": source, "text": text} for source, text in evidence
        ],
        "recognized": [],
    }

    def finish(status: str) -> dict[str, Any]:
        result["status"] = status
        return result

    if not evidence:
        collector.add(
            "N302",
            f"The input does not say what component {mcu_ref} is, so the "
            f"choice of profile '{profile}' could not be checked against "
            "the schematic.",
            stage=_STAGE,
            hint="Make sure --mcu is the device at this reference "
                 "designator. A Component column that names the device "
                 "(for example RP2040) lets PinmapGen check it.",
        )
        return finish(NOT_ESTABLISHED)

    mentions = [m for _source, text in evidence for m in find_mentions(text)]
    result["recognized"] = sorted({m.text.upper() for m in mentions})
    family = _PROFILE_FAMILY.get(profile)
    quoted = _quote(evidence)

    if family is None:
        # A custom profile: there is nothing to compare the text with.
        collector.add(
            "N302",
            f"The input describes {mcu_ref} as {quoted}. PinmapGen has no device "
            f"names for the custom profile '{profile}', so the choice of "
            "profile could not be checked against the schematic.",
            stage=_STAGE,
            hint="Make sure --mcu is the device at this reference "
                 "designator.",
        )
        return finish(NOT_ESTABLISHED)

    if not mentions:
        collector.add(
            "N302",
            f"The input describes {mcu_ref} as {quoted}, which does not "
            "name a device PinmapGen recognizes, so the choice of profile "
            f"'{profile}' could not be checked against the schematic.",
            stage=_STAGE,
            hint="Make sure --mcu is the device at this reference "
                 "designator. Component text that contains the part "
                 "number (for example RP2040) lets PinmapGen check it.",
        )
        return finish(NOT_ESTABLISHED)

    own = [m for m in mentions if m.profile == profile]
    definite = [
        m for m in mentions
        if m.profile != profile and (m.profile is not None
                                     or m.family != family)
    ]
    related = [
        m for m in mentions if m.profile is None and m.family == family
    ]

    if own and not definite and not related:
        collector.add(
            "I203",
            f"The input describes {mcu_ref} as {quoted}, which names the "
            f"device of profile '{profile}'.",
            stage=_STAGE,
        )
        return finish(MATCHED)

    if not own and definite:
        other = definite[0]
        if other.profile is not None:
            hint = (
                f"If {mcu_ref} is {other.what}, use --mcu {other.profile}. "
                f"If the '{profile}' device has another reference "
                "designator, select it with --mcu-ref. If the component "
                "text is wrong, correct it in the schematic."
            )
        else:
            hint = (
                f"PinmapGen has no profile for {other.what} (see "
                f"--list-mcus). If the '{profile}' device has another "
                "reference designator, select it with --mcu-ref. If the "
                "component text is wrong, correct it in the schematic."
            )
        collector.add(
            "E303",
            f"The input describes {mcu_ref} as {quoted}, which names "
            f"{_named(other, evidence)}, but the selected profile is "
            f"'{profile}'. The pin map would be built with another "
            "device's pin definitions.",
            stage=_STAGE, hint=hint,
        )
        return finish(MISMATCH)

    if own:
        others = ", ".join(
            f"'{m.text}'" for m in definite + related
        )
        message = (
            f"The input describes {mcu_ref} as {quoted}, which names the "
            f"device of profile '{profile}' and also {others}. PinmapGen "
            "cannot tell which one the part is."
        )
    else:
        other = related[0]
        message = (
            f"The input describes {mcu_ref} as {quoted}, which names "
            f"{_named(other, evidence)}. PinmapGen has no profile for "
            f"that device, and profile '{profile}' is for a different "
            "one; its pins and capabilities may not be the same."
        )
    collector.add(
        "W307", message, stage=_STAGE,
        hint="Check the pin map against the device's data sheet, or "
             "correct the component text or --mcu.",
    )
    return finish(UNCERTAIN)
