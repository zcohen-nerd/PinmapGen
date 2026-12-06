"""
MCU Profile System for PinmapGen.

Provides extensible MCU profiles that define pin normalization rules,
validation logic, and MCU-specific capabilities for different microcontroller families.
"""

import re
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any

from .connections import Connection, natural_key, nets_to_connections
from .diagnostics import DiagnosticCollector, Severity, render
from .naming import has_control_character
from .roles import PinRoleInferrer

# Roles that imply the MCU drives the pin — used to flag output-like nets
# on input-only pads.
_OUTPUT_ROLES = frozenset({
    "gpio.out", "led", "pwm", "dac", "clock",
    "uart.tx", "spi.mosi", "spi.sck", "spi.cs",
})


class PinCapability(Enum):
    """Enumeration of pin capabilities across different MCUs."""

    GPIO = "gpio"
    ADC = "adc"
    DAC = "dac"
    PWM = "pwm"
    I2C_SDA = "i2c_sda"
    I2C_SCL = "i2c_scl"
    SPI_MOSI = "spi_mosi"
    SPI_MISO = "spi_miso"
    SPI_SCK = "spi_sck"
    SPI_CS = "spi_cs"
    UART_TX = "uart_tx"
    UART_RX = "uart_rx"
    CAN_TX = "can_tx"
    CAN_RX = "can_rx"
    USB_DP = "usb_dp"
    USB_DM = "usb_dm"
    I2S_DATA = "i2s_data"
    I2S_BCLK = "i2s_bclk"
    I2S_LRCLK = "i2s_lrclk"
    # Constraint marker, not a peripheral: the pin has no output driver
    # (e.g. ESP32 GPIO34-39). validate_pin_assignment warns when an
    # output-like role lands on such a pin.
    INPUT_ONLY = "input_only"


@dataclass
class PinInfo:
    """Information about a specific MCU pin."""

    name: str
    capabilities: set[PinCapability]
    special_function: str | None = None
    special_function_short: str | None = None
    warnings: list[str] | None = None
    alternate_names: list[str] | None = None


@dataclass
class PeripheralInfo:
    """Information about MCU peripheral instances."""

    name: str
    instance: int
    pins: dict[str, str]  # role -> pin mapping


@dataclass(frozen=True)
class PinResolution:
    """How a raw schematic pin identifier was interpreted.

    ``kind`` is one of:

    - ``gpio``        resolved to the canonical pin in ``pin``
    - ``non_gpio``    a recognized pin that is not a firmware GPIO
    - ``numeric``     a bare number; needs explicit authorization
    - ``numeric_unsupported``  a bare number this profile cannot interpret
    - ``ambiguous``   a decorated name that names more than one pin
    - ``rejected``    a name the profile declares ambiguous
    - ``unknown``     not recognized at all
    """

    kind: str
    pin: str | None = None
    method: str | None = None  # exact | alias | pattern | numeric | decorated
    category: str | None = None
    detail: str | None = None


_BARE_NUMBER_RE = re.compile(r"\d+")
_EAGLE_INSTANCE_SUFFIX_RE = re.compile(r"@\d+$")


_OVERBAR_RE = re.compile(r"~\{([^}]*)\}")


def clean_pin_name(raw: str) -> str:
    """Uppercase, trim, and remove pure notation from a symbol pin name.

    - EAGLE names repeated pins ``GND@1``, ``GND@2``; the ``@n`` suffix
      only distinguishes symbol pins and is not part of the identity.
    - Active-low overbar markup (EAGLE ``!RESET``, KiCad ``~{RESET}``) is
      drawing notation, not part of the name.
    """
    text = _OVERBAR_RE.sub(r"\1", raw.strip().upper()).replace("!", "")
    return _EAGLE_INSTANCE_SUFFIX_RE.sub("", text.strip())


class MCUProfile(ABC):
    """Abstract base class for MCU profiles."""

    def __init__(self, mcu_name: str):
        """Initialize MCU profile with name and capabilities."""
        self.mcu_name = mcu_name.upper()
        self.pins: dict[str, PinInfo] = {}
        self.peripherals: list[PeripheralInfo] = []
        self._initialize_pin_definitions()
        self._initialize_peripherals()

    @abstractmethod
    def _initialize_pin_definitions(self) -> None:
        """Initialize pin definitions and capabilities for this MCU."""

    @abstractmethod
    def _initialize_peripherals(self) -> None:
        """Initialize peripheral definitions for this MCU."""

    @abstractmethod
    def normalize_pin_name(self, pin_name: str) -> str:
        """
        Normalize pin name according to MCU conventions.

        Args:
            pin_name: Raw pin name from schematic/CSV

        Returns:
            Normalized pin name

        Raises:
            ValueError: If pin name cannot be normalized
        """

    def resolve_pin(
        self, raw_pin: str, *, allow_numeric: bool = False,
    ) -> PinResolution:
        """Interpret a raw pin identifier without ever guessing.

        The base implementation serves Python profile classes: it defers
        to :meth:`normalize_pin_name` but still refuses bare numbers
        unless ``allow_numeric`` is set. ``TOMLProfile`` overrides it with
        the full rule set (aliases, patterns, decorated names, non-GPIO).
        """
        cleaned = clean_pin_name(raw_pin) if raw_pin else ""
        if not cleaned:
            return PinResolution("unknown", detail="pin name is empty")
        is_number = bool(_BARE_NUMBER_RE.fullmatch(cleaned))
        if is_number and not allow_numeric:
            return PinResolution("numeric")
        try:
            pin = self.normalize_pin_name(raw_pin)
        except ValueError as exc:
            if is_number:
                return PinResolution("numeric_unsupported", detail=str(exc))
            return PinResolution("unknown", detail=str(exc))
        return PinResolution(
            "gpio", pin=pin, method="numeric" if is_number else "profile",
        )

    def validate_pin_assignment(self, pin_name: str, role: str) -> list[str]:
        """
        Validate that a pin can fulfill the assigned role.

        Args:
            pin_name: Normalized pin name
            role: Assigned role/function

        Returns:
            List of validation warnings (empty if valid)
        """
        return [msg for _code, msg in self.pin_assignment_findings(pin_name, role)]

    def pin_assignment_findings(
        self, pin_name: str, role: str,
    ) -> list[tuple[str, str]]:
        """Like :meth:`validate_pin_assignment`, with diagnostic codes.

        Returns ``(code, message)`` pairs; every code is a WARNING.
        """
        warnings: list[tuple[str, str]] = []

        if pin_name not in self.pins:
            warnings.append((
                "W301",
                f"Pin {pin_name} not found in {self.mcu_name} pin definitions",
            ))
            return warnings

        pin_info = self.pins[pin_name]

        # Check if pin has warnings for general use
        if pin_info.warnings:
            warnings.extend(("W301", w) for w in pin_info.warnings)

        # A net whose name is unambiguously a power/ground rail should not
        # normally land on a GPIO at all — usually a naming accident or a
        # netlist artifact worth a second look.
        if role in ("power", "ground"):
            warnings.append((
                "W303",
                f"net looks like a power/ground rail but is assigned to "
                f"GPIO {pin_name} - verify this connection",
            ))

        # Input-only pads (no output driver) driven by an output-like role.
        if (
            PinCapability.INPUT_ONLY in pin_info.capabilities
            and role in _OUTPUT_ROLES
        ):
            warnings.append((
                "W304",
                f"{pin_name} is input-only, but net role '{role}' implies "
                "an output - move the signal to an output-capable pin",
            ))

        # Role-specific validation
        required_capability = self._role_to_capability(role)
        if required_capability and required_capability not in pin_info.capabilities:
            warnings.append((
                "W302",
                f"Pin {pin_name} may not support {role} "
                f"(missing {required_capability.value} capability)",
            ))

        return warnings

    def _role_to_capability(self, role: str) -> PinCapability | None:
        """Map role string to required capability."""
        role_mappings = {
            "adc": PinCapability.ADC,
            "dac": PinCapability.DAC,
            "pwm": PinCapability.PWM,
            "i2c.sda": PinCapability.I2C_SDA,
            "i2c.scl": PinCapability.I2C_SCL,
            "spi.mosi": PinCapability.SPI_MOSI,
            "spi.miso": PinCapability.SPI_MISO,
            "spi.sck": PinCapability.SPI_SCK,
            "spi.cs": PinCapability.SPI_CS,
            "uart.tx": PinCapability.UART_TX,
            "uart.rx": PinCapability.UART_RX,
            "can.tx": PinCapability.CAN_TX,
            "can.rx": PinCapability.CAN_RX,
            "can.h": PinCapability.CAN_TX,
            "can.l": PinCapability.CAN_RX,
            "usb.dp": PinCapability.USB_DP,
            "usb.dm": PinCapability.USB_DM,
            "usb.dn": PinCapability.USB_DM,
        }
        return role_mappings.get(role.lower())

    def detect_differential_pairs(
        self, nets: dict[str, list[str]]
    ) -> list[tuple[str, str]]:
        """
        Detect differential pairs in net names.

        Args:
            nets: Dictionary of net names to pins

        Returns:
            List of differential pair tuples (positive_net, negative_net)
        """
        diff_pairs = []
        # Sorted, not a set: iteration order decides which partner wins
        # when several candidates exist, and must not follow the hash seed.
        net_names = sorted(nets.keys(), key=natural_key)

        # Common differential pair patterns. (.*) variants allow an empty
        # prefix so bare CANH/CANL pair up; the +/- variants catch raw CAD
        # names like USB_D+ / USB_D-.
        diff_patterns = [
            (r"(.+)_P$", r"(.+)_N$"),  # Signal_P / Signal_N
            (r"(.+)_DP$", r"(.+)_DN$"),  # Signal_DP / Signal_DN
            (r"(.+)_DP$", r"(.+)_DM$"),  # USB style DP/DM (DP=positive)
            (r"(.+)DP$", r"(.+)DM$"),  # USBDP / USBDM
            (r"(.+)\+$", r"(.+)-$"),  # USB_D+ / USB_D-
            (r"(.*)CAN_?H$", r"(.*)CAN_?L$"),  # CANH/CANL, CAN_H/CAN_L
            (r"(.+)_PLUS$", r"(.+)_MINUS$"),  # Signal_PLUS / Signal_MINUS
        ]

        matched_pairs = set()

        for pos_pattern, neg_pattern in diff_patterns:
            for net_name in net_names:
                if net_name in matched_pairs:
                    continue

                # Check if this net matches the positive pattern
                pos_match = re.match(pos_pattern, net_name, re.IGNORECASE)
                if pos_match:
                    base_name = pos_match.group(1)

                    # Look for corresponding negative net
                    neg_match_pattern = neg_pattern.replace(
                        r"(.+)", re.escape(base_name)
                    ).replace(r"(.*)", re.escape(base_name))
                    for other_net in net_names:
                        if other_net in matched_pairs or other_net == net_name:
                            continue
                        if re.match(neg_match_pattern, other_net, re.IGNORECASE):
                            diff_pairs.append((net_name, other_net))
                            matched_pairs.add(net_name)
                            matched_pairs.add(other_net)
                            break

        return sorted(
            diff_pairs, key=lambda p: (natural_key(p[0]), natural_key(p[1])),
        )

    def validate_pinmap(self, nets: dict[str, list[str]]) -> list[str]:
        """
        Validate pinmap for definite conflicts.

        Only real errors live here (they fail ``--strict``); heuristics
        that can false-positive on legitimate designs are advisories —
        see :meth:`validate_pinmap_advisories`.

        Args:
            nets: Dictionary of net names to pins

        Returns:
            List of validation error messages
        """
        errors = []
        used_pins = {}  # pin -> net_name mapping

        # Check for duplicate pin usage — two signals on one pin is always
        # a genuine conflict.
        for net_name, pins in nets.items():
            for pin in pins:
                if pin in used_pins:
                    errors.append(
                        f"Pin {pin} used by multiple nets: '{net_name}' and '{used_pins[pin]}'"
                    )
                else:
                    used_pins[pin] = net_name

        return errors

    def validate_pinmap_advisories(self, nets: dict[str, list[str]]) -> list[str]:
        """
        Heuristic checks that deserve a look but can be legitimate.

        These are warnings, not errors: they never fail ``--strict``,
        because each has real-world false positives (bus nets that fan
        out, single-ended signals with pair-like names).

        Returns:
            List of advisory warning messages
        """
        warnings = []

        # Multi-pin nets that don't look like power rails.
        for net_name, pins in nets.items():
            if len(pins) > 1 and not self._is_valid_multipin_net(net_name, pins):
                warnings.append(
                    f"Net '{net_name}' connects to multiple pins {pins} - "
                    f"fine for a shared bus, otherwise check the routing"
                )

        # Lonely differential-pair halves. Only positive-style halves (and
        # CAN H/L, which are unambiguous) are flagged: a bare *_N net is
        # far more likely an active-low signal (RESET_N, CS_N) than half a
        # differential pair, so it is deliberately never reported.
        diff_pairs = self.detect_differential_pairs(nets)
        diff_nets = set()
        for pos, neg in diff_pairs:
            diff_nets.add(pos)
            diff_nets.add(neg)

        lonely_patterns = [
            r"(.+)_DP$",
            r"(.+)_DN$",
            r"(.+)_DM$",
            r"(.+)DP$",
            r"(.+)DM$",
            r"(.*)CAN_?H$",
            r"(.*)CAN_?L$",
            r"(.+)\+$",
            r"(.+)-$",
            r"(.+)_P$",
        ]

        for net_name in nets:
            if net_name not in diff_nets:
                for pattern in lonely_patterns:
                    if re.match(pattern, net_name, re.IGNORECASE):
                        warnings.append(
                            f"Potential lonely differential pair: '{net_name}' has no partner"
                        )
                        break

        return warnings

    def _is_valid_multipin_net(self, net_name: str, pins: list[str]) -> bool:
        """Check if a multi-pin net is valid (e.g., power rails)."""
        # Power and ground nets can legitimately connect to multiple pins
        power_patterns = [
            r".*VCC.*",
            r".*VDD.*",
            r".*VBUS.*",
            r".*3V3.*",
            r".*5V.*",
            r".*12V.*",
            r".*24V.*",
            r".*1V8.*",
            r".*GND.*",
            r".*VSS.*",
            r".*GROUND.*",
            r".*VREF.*",
            r".*AVDD.*",
            r".*DVDD.*",
            r".*VIN.*",
            r".*VOUT.*",
            r".*VBAT.*",
            r".*BATT.*",
            r".*VSYS.*",
            r".*VEE.*",
            r".*VCORE.*",
            r".*PWR.*",
            r".*POWER.*",
        ]

        for pattern in power_patterns:
            if re.match(pattern, net_name, re.IGNORECASE):
                return True

        return False

    def create_canonical_pinmap(
        self,
        nets: dict[str, list[str]] | None = None,
        *,
        connections: list[Connection] | None = None,
        collector: DiagnosticCollector | None = None,
        allow_numeric_pins: bool = False,
        ignore_pins: tuple[str, ...] | list[str] = (),
    ) -> dict[str, Any]:
        """
        Create the canonical pinmap, accounting for every input connection.

        Each connection ends up in exactly one ledger class (``gpio``,
        ``non_gpio``, ``duplicate``, ``ignored`` or ``rejected``); nothing
        disappears without a diagnostic. Output ordering depends only on
        the set of connections, never on their order in the input.

        Args:
            nets: Legacy ``{net: [raw pins]}`` mapping (used when
                ``connections`` is not given).
            connections: Connection records from a parser (preferred -
                they carry source lines and pad provenance).
            collector: Diagnostic collector for the run. When omitted, a
                private one is used and WARNING-or-worse diagnostics are
                printed to stderr (library use).
            allow_numeric_pins: Accept bare numbers as logical GPIO
                numbers where the profile defines that convention.
            ignore_pins: Symbol pin names the user explicitly excludes.
                A name is matched whole (after the same notation cleanup
                as every pin name: case, ``!``/``~{}`` overbars, EAGLE
                ``@n`` suffixes); there are no wildcards. Only a name
                this profile does not recognise is excluded - a request
                to leave out a GPIO, or a name that may be one, is
                refused with an error (E206).

        Returns:
            Canonical dictionary with pins, differential pairs, the
            connection ledger and metadata.
        """
        own_collector = collector is None
        if collector is None:
            collector = DiagnosticCollector(mcu=self.mcu_name.lower())
        if connections is None:
            connections = nets_to_connections(nets or {})

        ignored = {clean_pin_name(p) for p in ignore_pins}
        ignore_seen: set[str] = set()
        role_inferrer = PinRoleInferrer()
        normalized: dict[str, list[str]] = {}
        ledger: list[dict[str, Any]] = []
        non_gpio_by_category: dict[str, int] = {}
        # note -> [(category, raw pin, net)] for connected non-GPIO pins
        # that the MCU could also use as GPIOs.
        gpio_capable: dict[str, list[tuple[str, str, str]]] = {}

        ordered = sorted(
            connections,
            key=lambda c: (natural_key(c.net), natural_key(c.pin),
                           c.line if c.line is not None else -1),
        )
        for conn in ordered:
            entry: dict[str, Any] = {"net": conn.net, "raw_pin": conn.pin}
            if conn.pad:
                entry["pad"] = conn.pad
            ledger.append(entry)
            where = {"net": conn.net, "raw_pin": conn.pin, "line": conn.line}

            if has_control_character(conn.net) or has_control_character(
                conn.pin
            ):
                # A line break or other control character inside a name
                # (possible in XML through a character reference) cannot
                # be carried into generated code or documentation intact.
                entry["kind"] = "rejected"
                entry["reason"] = "control_character"
                collector.add(
                    "E105",
                    f"Net {conn.net!r} / pin {conn.pin!r} has a control "
                    "character (line break, tab, ...) in its name; the "
                    "connection was not mapped.",
                    stage="normalize", **where,
                    hint="Rename the net or pin in the schematic.",
                )
                continue

            res = self.resolve_pin(conn.pin, allow_numeric=allow_numeric_pins)

            cleaned_name = clean_pin_name(conn.pin)
            if cleaned_name in ignored:
                ignore_seen.add(cleaned_name)
                if res.kind == "unknown":
                    entry["kind"] = "ignored"
                    collector.add(
                        "N203",
                        f"Pin '{conn.pin}' on net '{conn.net}' was excluded "
                        "by --ignore-pin and is not part of the pin map.",
                        stage="normalize", **where,
                    )
                    continue
                if res.kind != "non_gpio":
                    # Leaving out a GPIO, or a name that may be one, would
                    # publish a pin map that looks complete and is not.
                    self._report_ignore_refused(collector, conn, res, where)
                # A recognised non-GPIO pin is left out anyway; the
                # request changes nothing and the connection keeps its
                # non_gpio classification.

            if res.kind == "non_gpio":
                entry["kind"] = "non_gpio"
                entry["category"] = res.category or "other"
                non_gpio_by_category[entry["category"]] = (
                    non_gpio_by_category.get(entry["category"], 0) + 1
                )
                if res.detail:
                    gpio_capable.setdefault(res.detail, []).append(
                        (entry["category"], conn.pin, conn.net)
                    )
                continue

            if res.kind != "gpio":
                entry["kind"] = "rejected"
                self._report_unresolved(collector, conn, res, where)
                entry["reason"] = res.kind
                continue

            pin = res.pin
            entry["pin"] = pin
            entry["resolution"] = res.method
            if res.method == "numeric":
                collector.add(
                    "N201",
                    f"Bare number '{conn.pin}' on net '{conn.net}' was "
                    f"interpreted as logical GPIO {pin} because "
                    "--allow-numeric-pins was given.",
                    stage="normalize", pin=pin, **where,
                )
            elif res.method == "decorated":
                collector.add(
                    "N202",
                    f"Decorated pin name '{conn.pin}' on net "
                    f"'{conn.net}' was interpreted as {pin}.",
                    stage="normalize", pin=pin, **where,
                )

            pins = normalized.setdefault(conn.net, [])
            if pin in pins:
                # Two spellings of one pin on one net (GP5 and GPIO5), or
                # a repeated row: the same connection stated twice.
                entry["kind"] = "duplicate"
                collector.add(
                    "I202",
                    f"'{conn.pin}' on net '{conn.net}' repeats the "
                    f"connection to {pin}; counted once.",
                    stage="normalize", pin=pin, **where,
                )
                continue
            entry["kind"] = "gpio"
            pins.append(pin)

        for pins in normalized.values():
            pins.sort(key=natural_key)
        normalized = dict(sorted(normalized.items(),
                                 key=lambda kv: natural_key(kv[0])))

        for name in sorted(ignored - ignore_seen, key=natural_key):
            collector.add(
                "N204",
                f"--ignore-pin {name} matched no pin of this part; the "
                "option had no effect.",
                stage="normalize",
                hint="The name must be the whole pin name as the input "
                     "writes it; wildcards and lists are not supported.",
            )

        if non_gpio_by_category:
            total = sum(non_gpio_by_category.values())
            detail = ", ".join(
                f"{n} {cat}" for cat, n in sorted(non_gpio_by_category.items())
            )
            collector.add(
                "I201",
                f"{total} connection(s) to recognized non-GPIO pins were "
                f"accounted for and left out of the pin map ({detail}).",
                stage="normalize",
            )

        for note in sorted(gpio_capable):
            hits = gpio_capable[note]
            listed = ", ".join(f"{pin} (net '{net}')" for _c, pin, net in hits)
            categories = "/".join(sorted({c for c, _p, _n in hits}))
            collector.add(
                "I204",
                f"{len(hits)} connection(s) left out of the pin map as "
                f"{categories} pins are to pins {self.mcu_name} can also "
                f"use as GPIOs: {listed}. {note}",
                stage="normalize",
            )

        # -- Connectivity validation -----------------------------------
        owners: dict[str, list[str]] = {}
        for net_name, pins in normalized.items():
            for pin in pins:
                owners.setdefault(pin, []).append(net_name)
        for pin in sorted(owners, key=natural_key):
            nets_on_pin = owners[pin]
            if len(nets_on_pin) > 1:
                quoted = " and ".join(f"'{n}'" for n in nets_on_pin)
                collector.add(
                    "E301",
                    f"Pin {pin} used by multiple nets: {quoted}",
                    stage="validate", pin=pin,
                    hint="A pin can carry one signal. Check the schematic "
                         "for a short or a mislabelled net.",
                )

        if not normalized:
            collector.add(
                "E302",
                "No usable signal pins: none of the "
                f"{len(connections)} connection(s) of this part resolved "
                f"to a {self.mcu_name} GPIO.",
                stage="validate",
                hint="Check --mcu and --mcu-ref, and that the Pin column "
                     "holds the symbol's pin names.",
            )

        for net_name, pins in normalized.items():
            role = role_inferrer.infer_role(net_name)
            for pin in pins:
                for code, message in self.pin_assignment_findings(
                    pin, role.value
                ):
                    if code == "W301":
                        # An advisory about the pin itself: recorded once
                        # per pin, however many nets touch it.
                        collector.add(
                            code,
                            message if pin in message
                            else f"{pin}: {message}",
                            stage="validate", pin=pin,
                        )
                    else:
                        collector.add(
                            code, f"Net '{net_name}': {message}",
                            stage="validate", net=net_name, pin=pin,
                        )
            if len(pins) > 1:
                collector.add(
                    "W305",
                    f"Net '{net_name}' connects to {len(pins)} MCU pins "
                    f"({', '.join(pins)}). Firmware outputs define one "
                    "indexed constant per pin and no single constant "
                    "for the net - check that the routing is intended.",
                    stage="validate", net=net_name,
                )

        for message in self._lonely_pair_warnings(normalized):
            collector.add("W306", message, stage="validate")

        diff_pairs = self.detect_differential_pairs(normalized)

        special_pins_used = sorted(
            {
                pin
                for net_pins in normalized.values()
                for pin in net_pins
                if pin in self.pins and self.pins[pin].special_function
            },
            key=natural_key,
        )

        # Extract special-function metadata from pin definitions so that
        # emitters can use it without hard-coded look-up tables.
        special_functions_short: dict[str, str] = {}
        special_functions_long: dict[str, str] = {}
        for pin_name, pin_info in self.pins.items():
            if pin_info.special_function:
                special_functions_long[pin_name] = pin_info.special_function
                special_functions_short[pin_name] = (
                    pin_info.special_function_short
                    or pin_info.special_function
                )

        ledger.sort(key=lambda e: (
            natural_key(e["net"]), natural_key(e["raw_pin"]), e["kind"],
        ))
        accounting = {"connections": len(ledger)}
        for kind in ("gpio", "non_gpio", "duplicate", "ignored", "rejected"):
            accounting[kind] = sum(1 for e in ledger if e["kind"] == kind)
        if sum(accounting[k] for k in accounting if k != "connections") != len(
            connections
        ):  # pragma: no cover - invariant
            msg = "internal error: connection accounting does not balance"
            raise AssertionError(msg)

        canonical = {
            "mcu": self.mcu_name.lower(),
            "pins": normalized,
            "differential_pairs": [
                {"positive": pos, "negative": neg} for pos, neg in diff_pairs
            ],
            "connections": ledger,
            "metadata": {
                "total_nets": len(normalized),
                "total_pins": sum(len(pins) for pins in normalized.values()),
                "differential_pairs_count": len(diff_pairs),
                "special_pins_used": special_pins_used,
                "accounting": accounting,
                "special_functions_short": special_functions_short,
                "special_functions_long": special_functions_long,
            },
        }
        apply_diagnostics(canonical, collector)

        if own_collector:
            for line in render(collector.sorted()):
                print(line, file=sys.stderr)
        return canonical

    def _report_ignore_refused(
        self,
        collector: DiagnosticCollector,
        conn: Connection,
        res: PinResolution,
        where: dict[str, Any],
    ) -> None:
        """Record the ERROR for an --ignore-pin request that is refused."""
        mcu = self.mcu_name
        if res.kind == "gpio":
            why = f"it is {mcu} pin {res.pin}"
            extra = {"pin": res.pin}
        elif res.kind in ("numeric", "numeric_unsupported"):
            why = "a bare number may be a GPIO number"
            extra = {}
        elif res.kind == "ambiguous":
            why = f"it names more than one {mcu} pin ({res.detail})"
            extra = {}
        else:
            why = (
                f"it is a label that may name a {mcu} GPIO and is refused "
                "for that reason"
            )
            extra = {}
        collector.add(
            "E206",
            f"--ignore-pin was refused for pin '{conn.pin}' on net "
            f"'{conn.net}': {why}. Only a pin name {mcu} does not "
            "recognise can be excluded; the connection was not left out.",
            stage="normalize",
            hint="Remove this --ignore-pin. It is for symbol pins that "
                 "are not MCU signals at all; a connected GPIO left out "
                 "of the pin map would be missing from the firmware "
                 "without any sign of it.",
            **extra, **where,
        )

    def _report_unresolved(
        self,
        collector: DiagnosticCollector,
        conn: Connection,
        res: PinResolution,
        where: dict[str, Any],
    ) -> None:
        """Record the ERROR for a connection whose pin was not resolved."""
        mcu = self.mcu_name
        pad_note = (
            f" (package pad {conn.pad})" if conn.pad else ""
        )
        if res.kind == "numeric":
            collector.add(
                "E202",
                f"Pin '{conn.pin}' on net '{conn.net}' is a bare number. "
                "It could be a logical GPIO number or a physical package "
                "pad number, and the two are different pins.",
                stage="normalize",
                hint="Export the symbol's pin name (e.g. GPIO4). If the "
                     "column really holds logical GPIO numbers, rerun "
                     "with --allow-numeric-pins.",
                **where,
            )
        elif res.kind == "numeric_unsupported":
            collector.add(
                "E203",
                f"Bare number '{conn.pin}' on net '{conn.net}' cannot be "
                f"interpreted for {mcu}: {res.detail}",
                stage="normalize", **where,
            )
        elif res.kind == "ambiguous":
            collector.add(
                "E204",
                f"Pin name '{conn.pin}' on net '{conn.net}' names more "
                f"than one {mcu} pin ({res.detail}).",
                stage="normalize", **where,
            )
        elif res.kind == "rejected":
            collector.add(
                "E205",
                f"Pin name '{conn.pin}' on net '{conn.net}' is not "
                f"accepted for {mcu}: {res.detail}",
                stage="normalize", **where,
            )
        else:
            collector.add(
                "E201",
                f"Pin '{conn.pin}'{pad_note} on net '{conn.net}' is not "
                f"a known {mcu} pin name; the connection was not mapped.",
                stage="normalize",
                hint="Use the MCU's own pin name (run 'pinmapgen "
                     f"profiles check {mcu.lower()}'). If this symbol pin "
                     "is not a firmware-controlled signal, exclude it "
                     "explicitly with --ignore-pin NAME.",
                **where,
            )

    def _lonely_pair_warnings(self, nets: dict[str, list[str]]) -> list[str]:
        """Differential-pair halves with no partner (heuristic)."""
        paired = set()
        for pos, neg in self.detect_differential_pairs(nets):
            paired.add(pos)
            paired.add(neg)
        # Only positive-style halves and CAN H/L are flagged: a bare *_N
        # net is far more likely an active-low signal than half a pair.
        lonely_patterns = [
            r"(.+)_DP$", r"(.+)_DN$", r"(.+)_DM$", r"(.+)DP$", r"(.+)DM$",
            r"(.*)CAN_?H$", r"(.*)CAN_?L$", r"(.+)\+$", r"(.+)-$",
            r"(.+)_P$",
        ]
        out = []
        for net_name in sorted(nets, key=natural_key):
            if net_name in paired:
                continue
            if any(re.match(p, net_name, re.IGNORECASE)
                   for p in lonely_patterns):
                out.append(
                    f"Potential lonely differential pair: '{net_name}' "
                    "has no partner"
                )
        return out


# Diagnostic codes that mean "this connection's pin was not mapped".
_DROP_CODES = frozenset(
    {"E105", "E201", "E202", "E203", "E204", "E205"}
)
# (E206, a refused --ignore-pin, is not one of them: that connection is
# mapped or rejected by its own rule and reported separately.)


def apply_diagnostics(
    canonical: dict[str, Any], collector: DiagnosticCollector,
) -> None:
    """Write the collector's state into the canonical dict.

    Called whenever diagnostics may have changed (after normalization,
    after identifier mapping, after output preflight) so that the
    ``diagnostics`` array and the legacy summary lists in ``metadata``
    are always views of the one collector.
    """
    metadata = canonical.setdefault("metadata", {})
    # Diagnostics about the output directory (stage "output": locks, stale
    # files, recovery) describe where the files were written, not the pin
    # map; they are reported on the console and in the diagnostics file
    # but kept out of the artifacts so identical input always produces
    # identical files.
    items = [d for d in collector.sorted() if d.stage != "output"]
    canonical["diagnostics"] = [d.to_dict() for d in items]
    metadata["diagnostic_counts"] = {
        sev.label.lower(): sum(1 for d in items if d.severity == sev)
        for sev in reversed(Severity)
    }
    # Pre-0.6 summary fields, kept for consumers that read them.
    metadata["validation_errors"] = [
        d.message for d in items
        if d.severity >= Severity.ERROR and d.code not in _DROP_CODES
    ]
    metadata["validation_warnings"] = [
        d.message for d in items if d.severity == Severity.WARNING
    ]
    metadata["dropped_pins"] = [
        {"pin": d.raw_pin or "", "net": d.net or "", "reason": d.message,
         "code": d.code}
        for d in items
        if d.severity == Severity.ERROR and d.code in _DROP_CODES
    ]
