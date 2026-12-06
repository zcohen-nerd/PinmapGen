"""
TOML-based MCU Profile Loader for PinmapGen.

Loads MCU pin definitions, normalization rules, and peripheral descriptions
from declarative TOML files so that users can add MCU support without writing
any Python.  The resulting ``TOMLProfile`` instances are fully compatible with
the existing ``MCUProfile`` ABC.

Requires Python 3.11+ (stdlib ``tomllib``).
"""

from __future__ import annotations

import logging
import re
import tomllib
from pathlib import Path
from typing import Any

from .mcu_profiles import (
    MCUProfile,
    PeripheralInfo,
    PinCapability,
    PinInfo,
    PinResolution,
    clean_pin_name,
)
from .profile_schema import validate_profile_toml

_logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_CAPABILITY_MAP: dict[str, PinCapability] = {c.value: c for c in PinCapability}


def _parse_capability(name: str) -> PinCapability:
    """Convert a lowercase capability string to the ``PinCapability`` enum.

    Raises:
        ValueError: If *name* is not a recognised capability.
    """
    cap = _CAPABILITY_MAP.get(name.lower())
    if cap is None:
        valid = ", ".join(sorted(_CAPABILITY_MAP))
        msg = f"Unknown pin capability '{name}'. Valid values: {valid}"
        raise ValueError(msg)
    return cap


def _parse_capabilities(names: list[str]) -> set[PinCapability]:
    return {_parse_capability(n) for n in names}


def _expand_range(range_cfg: dict[str, Any]) -> list[str]:
    """Expand a range config ``{prefix, start, end}`` into pin name strings."""
    prefix = range_cfg["prefix"]
    start = int(range_cfg["start"])
    end = int(range_cfg["end"])
    return [f"{prefix}{i}" for i in range(start, end + 1)]


# ---------------------------------------------------------------------------
# Compiled normalisation pattern
# ---------------------------------------------------------------------------

# Placeholder syntax: {0}, {1}, … insert capture groups verbatim;
# {0:02} zero-pads the group to the given width (needed by profiles whose
# canonical names are zero-padded, e.g. nRF52840 "P0_05", SAMD "PA02").
_PLACEHOLDER_RE = re.compile(r"\{(\d+)(?::0(\d+))?\}")


class _NormPattern:
    """A single regex → output-template normalisation rule."""

    __slots__ = ("compiled", "output")

    def __init__(self, regex: str, output: str) -> None:
        self.compiled: re.Pattern[str] = re.compile(regex, re.IGNORECASE)
        self.output = output

    def try_match(self, text: str) -> str | None:
        """Return the formatted output if *text* matches, else ``None``."""
        m = self.compiled.fullmatch(text)
        if m is None:
            return None
        groups = m.groups()

        def _substitute(placeholder: re.Match[str]) -> str:
            index = int(placeholder.group(1))
            if index >= len(groups) or groups[index] is None:
                return placeholder.group(0)
            value = groups[index]
            width = placeholder.group(2)
            return value.zfill(int(width)) if width else value

        return _PLACEHOLDER_RE.sub(_substitute, self.output)


# ---------------------------------------------------------------------------
# TOMLProfile
# ---------------------------------------------------------------------------

class TOMLProfile(MCUProfile):
    """An ``MCUProfile`` whose pin data is loaded entirely from a TOML file.

    TOML schema
    -----------
    See ``profiles/README.md`` for the full specification.  The top-level
    keys are ``[profile]``, ``[normalization]``, ``[[pins.groups]]``,
    ``[[pins.individual]]``, and ``[[peripherals]]``.
    """

    def __init__(self, toml_path: Path | str) -> None:
        self._toml_path = Path(toml_path)
        self._config = self._load_toml(self._toml_path)

        # Validate schema BEFORE hydration — fail fast with clear errors.
        self.validation_warnings = validate_profile_toml(
            self._config, self._toml_path,
        )
        for w in self.validation_warnings:
            _logger.warning("%s: %s", self._toml_path.name, w)

        profile_cfg = self._config.get("profile", {})
        name: str = profile_cfg.get("name", self._toml_path.stem)

        # Normalization helpers (populated before super().__init__ calls
        # _initialize_pin_definitions / _initialize_peripherals).
        norm_cfg = self._config.get("normalization", {})
        self._canonical_prefix: str = norm_cfg.get("canonical_prefix", "")
        self._allow_numeric: bool = norm_cfg.get("allow_numeric", False)
        self._aliases: dict[str, str] = {
            k.upper(): v for k, v in norm_cfg.get("aliases", {}).items()
        }
        self._patterns: list[_NormPattern] = [
            _NormPattern(p["regex"], p["output"])
            for p in norm_cfg.get("patterns", [])
        ]
        # Names the profile refuses because they mean different pins on
        # different packages/boards: NAME -> explanation.
        self._rejected: dict[str, str] = {
            k.upper(): v for k, v in norm_cfg.get("rejected", {}).items()
        }
        # Recognized pins that are not firmware GPIOs (supply, ground,
        # crystal, ...): exact names and full-match regexes per category.
        self._non_gpio_names: dict[str, str] = {}
        self._non_gpio_patterns: list[tuple[re.Pattern[str], str]] = []
        # Category -> note, for groups whose pins the MCU can also use as
        # GPIOs (reported with I204 when such a pin is connected).
        self._gpio_capable_notes: dict[str, str] = {}
        for group in self._config.get("non_gpio", []):
            category = group.get("category", "other")
            for pin_name in group.get("names", []):
                self._non_gpio_names[pin_name.upper()] = category
            for regex in group.get("patterns", []):
                self._non_gpio_patterns.append(
                    (re.compile(regex, re.IGNORECASE), category)
                )
            if group.get("gpio_capable"):
                for pin_name in group.get("names", []):
                    self._gpio_capable_notes[pin_name.upper()] = (
                        group["gpio_capable"]
                    )

        # Store display metadata for downstream use.
        self.display_name: str = profile_cfg.get("display_name", name.upper())
        self.description: str = profile_cfg.get("description", "")
        self.family: str = profile_cfg.get("family", "")

        super().__init__(name)

    # -- TOML loading -------------------------------------------------------

    @staticmethod
    def _load_toml(path: Path) -> dict[str, Any]:
        with path.open("rb") as fh:
            return tomllib.load(fh)

    # -- MCUProfile abstract implementations --------------------------------

    def _initialize_pin_definitions(self) -> None:
        pins_cfg = self._config.get("pins", {})

        # 1. Process groups first (range or explicit names).
        for group in pins_cfg.get("groups", []):
            caps = _parse_capabilities(group.get("capabilities", ["gpio"]))

            if "range" in group:
                names = _expand_range(group["range"])
            elif "names" in group:
                names = list(group["names"])
            else:
                continue

            for pin_name in names:
                self.pins[pin_name] = PinInfo(
                    name=pin_name,
                    capabilities=caps.copy(),
                )

        # 2. Process individual pins (may extend or override groups).
        for pin in pins_cfg.get("individual", []):
            name = pin["name"]

            if name in self.pins:
                info = self.pins[name]
            else:
                info = PinInfo(name=name, capabilities=set())
                self.pins[name] = info

            # Full replacement of capabilities.
            if "capabilities" in pin:
                info.capabilities = _parse_capabilities(pin["capabilities"])

            # Additive capabilities (on top of group or existing).
            if "add_capabilities" in pin:
                info.capabilities |= _parse_capabilities(pin["add_capabilities"])

            if "special_function" in pin:
                info.special_function = pin["special_function"]
            if "special_function_short" in pin:
                info.special_function_short = pin["special_function_short"]
            if "warnings" in pin:
                info.warnings = list(pin["warnings"])
            if "alternate_names" in pin:
                info.alternate_names = list(pin["alternate_names"])

    def _initialize_peripherals(self) -> None:
        for peri in self._config.get("peripherals", []):
            self.peripherals.append(
                PeripheralInfo(
                    name=peri["name"],
                    instance=peri.get("instance", 0),
                    pins=dict(peri.get("pins", {})),
                )
            )

    # Separators that join several names in one symbol pin name.
    _STRONG_SPLIT_RE = re.compile(r"[\s/()\[\],;|]+")
    _WEAK_SPLIT_RE = re.compile(r"[-_]+")

    def _resolve_token(self, token: str) -> tuple[str, str] | None:
        """Resolve one exact token to ``(canonical pin, method)``.

        Only explicit knowledge is used: an alias, a canonical name, or a
        profile-declared pattern. Bare numbers are never resolved here.
        """
        if token in self._aliases:
            canonical = self._aliases[token]
            if canonical in self.pins:
                return canonical, "alias"
        if token in self.pins:
            return token, "exact"
        for pat in self._patterns:
            candidate = pat.try_match(token)
            if candidate is not None and candidate in self.pins:
                return candidate, "pattern"
        return None

    def _non_gpio_category(self, token: str) -> str | None:
        if token in self._non_gpio_names:
            return self._non_gpio_names[token]
        for pattern, category in self._non_gpio_patterns:
            if pattern.fullmatch(token):
                return category
        return None

    def resolve_pin(
        self, raw_pin: str, *, allow_numeric: bool = False,
    ) -> PinResolution:
        """Interpret *raw_pin* using only what the profile declares.

        Order of precedence:

        1. Names the profile rejects as ambiguous.
        2. Alias, canonical name, or profile pattern (whole name).
        3. Recognized non-GPIO pin (whole name).
        4. Bare number - only with ``allow_numeric`` and only when the
           profile defines a logical GPIO numbering.
        5. Decorated symbol name (``GPIO26_ADC0``, ``PA13/SWDIO``): the
           parts are resolved individually and must agree on one pin.

        Nothing is inferred from a name's shape beyond these rules.
        """
        cleaned = clean_pin_name(raw_pin) if raw_pin else ""
        if not cleaned:
            return PinResolution("unknown", detail="pin name is empty")

        if cleaned in self._rejected:
            return PinResolution("rejected", detail=self._rejected[cleaned])

        direct = self._resolve_token(cleaned)
        if direct is not None:
            return PinResolution("gpio", pin=direct[0], method=direct[1])

        category = self._non_gpio_category(cleaned)
        if category is not None:
            return PinResolution(
                "non_gpio", category=category,
                detail=self._gpio_capable_notes.get(cleaned),
            )

        if cleaned.isascii() and cleaned.isdigit():
            if not allow_numeric:
                return PinResolution("numeric")
            if self._allow_numeric:
                candidate = f"{self._canonical_prefix}{int(cleaned)}"
                if candidate in self.pins:
                    return PinResolution(
                        "gpio", pin=candidate, method="numeric",
                    )
                return PinResolution(
                    "numeric_unsupported",
                    detail=f"{candidate} is not a pin of {self.mcu_name}",
                )
            return PinResolution(
                "numeric_unsupported",
                detail=f"{self.mcu_name} pins are not identified by a "
                       "single logical number",
            )

        return self._resolve_decorated(cleaned)

    def _resolve_decorated(self, cleaned: str) -> PinResolution:
        """Resolve a multi-part symbol pin name, or report why not."""
        strong = [t for t in self._STRONG_SPLIT_RE.split(cleaned) if t]
        found: dict[str, None] = {}
        rejected: list[str] = []
        non_gpio: str | None = None
        non_gpio_note: str | None = None
        split_happened = len(strong) > 1
        for token in strong:
            hit = self._resolve_token(token)
            if hit is not None:
                found[hit[0]] = None
                continue
            if token in self._rejected:
                rejected.append(token)
                continue
            weak = [t for t in self._WEAK_SPLIT_RE.split(token) if t]
            if len(weak) > 1:
                split_happened = True
                for sub in weak:
                    sub_hit = self._resolve_token(sub)
                    if sub_hit is not None:
                        found[sub_hit[0]] = None
                    elif sub in self._rejected:
                        rejected.append(sub)
            if non_gpio is None:
                non_gpio = self._non_gpio_category(token)
                non_gpio_note = self._gpio_capable_notes.get(token)

        if not split_happened:
            return PinResolution(
                "unknown",
                detail=f"Cannot normalize pin name '{cleaned}' "
                       f"for {self.mcu_name}",
            )
        if len(found) > 1:
            return PinResolution(
                "ambiguous", detail=" vs ".join(sorted(found)),
            )
        if len(found) == 1:
            # A rejected label next to an explicit pin name ("GPIO26/ADC0"
            # on RP2350) does not matter: the pin name itself is exact.
            return PinResolution(
                "gpio", pin=next(iter(found)), method="decorated",
            )
        if rejected:
            return PinResolution(
                "rejected",
                detail=f"'{rejected[0]}': {self._rejected[rejected[0]]}",
            )
        if non_gpio is not None:
            return PinResolution(
                "non_gpio", category=non_gpio, detail=non_gpio_note,
            )
        return PinResolution(
            "unknown",
            detail=f"Cannot normalize pin name '{cleaned}' "
                   f"for {self.mcu_name}",
        )

    def normalize_pin_name(
        self, pin_name: str, allow_numeric: bool = False,
    ) -> str:
        """Return the canonical GPIO name for *pin_name*.

        A thin wrapper over :meth:`resolve_pin` for callers that only
        want a GPIO name. Bare numbers are refused unless
        ``allow_numeric`` is true.

        Raises:
            ValueError: If *pin_name* does not resolve to a GPIO.
        """
        if not pin_name:
            msg = "Pin name cannot be empty"
            raise ValueError(msg)
        res = self.resolve_pin(pin_name, allow_numeric=allow_numeric)
        if res.kind == "gpio" and res.pin is not None:
            return res.pin
        if res.kind == "numeric":
            msg = (
                f"Cannot normalize pin name '{pin_name}' for "
                f"{self.mcu_name}: a bare number may be a GPIO number or "
                "a package pad number (pass allow_numeric=True / "
                "--allow-numeric-pins to accept it as a GPIO number)"
            )
            raise ValueError(msg)
        if res.kind == "non_gpio":
            msg = (
                f"Cannot normalize pin name '{pin_name}' for "
                f"{self.mcu_name}: it is a recognized non-GPIO pin "
                f"({res.category})"
            )
            raise ValueError(msg)
        msg = (
            f"Cannot normalize pin name '{pin_name}' "
            f"for {self.mcu_name}"
        )
        if res.detail and res.kind in ("ambiguous", "rejected",
                                       "numeric_unsupported"):
            msg += f": {res.detail}"
        raise ValueError(msg)

    # -- Convenience --------------------------------------------------------

    def __repr__(self) -> str:
        return (
            f"TOMLProfile({self._toml_path.name!r}, "
            f"pins={len(self.pins)}, peripherals={len(self.peripherals)})"
        )
