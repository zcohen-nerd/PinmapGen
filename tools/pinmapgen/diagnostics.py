"""Structured diagnostics shared by every stage of the PinmapGen pipeline.

One :class:`DiagnosticCollector` is created per run and handed to the
parsers, the profile, the identifier mapper, the output preflight and the
output transaction. Console messages, the final summary, severity counts,
the process exit code, the log file and the ``diagnostics`` array in
``pinmap.json`` are all derived from that single collection, so they cannot
disagree with one another.

Severity policy (see ``docs/diagnostics.md``):

========  ===================================================  =======  ======
Severity  Meaning                                              Default  Strict
========  ===================================================  =======  ======
FATAL     Input cannot be interpreted / run cannot complete    stop     stop
ERROR     Mapping is wrong, incomplete, ambiguous or cannot    stop     stop
          be represented safely
WARNING   Possible engineering issue that cannot be proven     write    stop
NOTICE    An explicitly permitted assumption or transformation write    write
INFO      Expected and harmless processing information         write    write
========  ===================================================  =======  ======
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, fields
from typing import Any

# Process exit codes. These are a documented public contract.
EXIT_OK = 0
EXIT_FATAL = 1
EXIT_USAGE = 2
EXIT_VALIDATION = 3


class Severity(enum.IntEnum):
    """Diagnostic severity, ordered so that a larger value is more severe."""

    INFO = 10
    NOTICE = 20
    WARNING = 30
    ERROR = 40
    FATAL = 50

    @property
    def label(self) -> str:
        return self.name


# Stable diagnostic codes: code -> (slug, default severity).
#
# The letter gives the severity class (F/E/W/N/I); the hundreds digit gives
# the stage: 0 run/IO, 1 input parsing, 2 pin identity, 3 connectivity
# validation, 4 output preflight, 5 output transaction, 6 schematic
# structure. Codes are never reused for a different meaning.
CODES: dict[str, tuple[str, Severity]] = {
    # -- FATAL ---------------------------------------------------------
    "F001": ("input-not-found", Severity.FATAL),
    "F002": ("input-unreadable", Severity.FATAL),
    "F003": ("input-format", Severity.FATAL),
    "F004": ("header-ambiguous", Severity.FATAL),
    "F005": ("pad-only-input", Severity.FATAL),
    "F006": ("unsafe-xml", Severity.FATAL),
    "F007": ("hierarchical-design-unsupported", Severity.FATAL),
    "F008": ("unknown-profile", Severity.FATAL),
    "F009": ("profile-invalid", Severity.FATAL),
    "F010": ("mcu-ref-not-found", Severity.FATAL),
    "F011": ("output-not-writable", Severity.FATAL),
    "F012": ("output-transaction-failed", Severity.FATAL),
    "F013": ("output-locked", Severity.FATAL),
    "F014": ("output-rollback-failed", Severity.FATAL),
    "F099": ("internal-error", Severity.FATAL),
    # -- ERROR ---------------------------------------------------------
    "E101": ("csv-malformed-quoting", Severity.ERROR),
    "E102": ("csv-record-too-long", Severity.ERROR),
    "E103": ("csv-missing-field", Severity.ERROR),
    "E104": ("csv-field-linebreak", Severity.ERROR),
    "E105": ("name-control-character", Severity.ERROR),
    "E106": ("schematic-incomplete-pin-reference", Severity.ERROR),
    "E201": ("pin-unknown", Severity.ERROR),
    "E202": ("pin-numeric-ambiguous", Severity.ERROR),
    "E203": ("pin-numeric-unsupported", Severity.ERROR),
    "E204": ("pin-decorated-ambiguous", Severity.ERROR),
    "E205": ("pin-name-rejected", Severity.ERROR),
    "E206": ("ignore-pin-refused", Severity.ERROR),
    "E301": ("pin-conflict", Severity.ERROR),
    "E302": ("no-signal-pins", Severity.ERROR),
    "E303": ("mcu-identity-mismatch", Severity.ERROR),
    "E401": ("output-unrepresentable", Severity.ERROR),
    "E402": ("arduino-numbering-unavailable", Severity.ERROR),
    # -- WARNING -------------------------------------------------------
    "W301": ("pin-advisory", Severity.WARNING),
    "W302": ("capability-mismatch", Severity.WARNING),
    "W303": ("rail-on-gpio", Severity.WARNING),
    "W304": ("output-role-on-input-only-pin", Severity.WARNING),
    "W305": ("multi-pin-net", Severity.WARNING),
    "W306": ("lonely-differential-half", Severity.WARNING),
    "W307": ("mcu-identity-uncertain", Severity.WARNING),
    "W402": ("micropython-port-missing", Severity.WARNING),
    "W501": ("stale-artifact-not-owned", Severity.WARNING),
    # -- NOTICE --------------------------------------------------------
    "N101": ("csv-dialect", Severity.NOTICE),
    "N102": ("csv-row-other-part-skipped", Severity.NOTICE),
    "N201": ("numeric-pin-accepted", Severity.NOTICE),
    "N202": ("decorated-pin-name", Severity.NOTICE),
    "N203": ("pin-ignored-by-user", Severity.NOTICE),
    "N204": ("ignore-pin-unused", Severity.NOTICE),
    "N301": ("identifier-renamed", Severity.NOTICE),
    "N302": ("mcu-identity-not-established", Severity.NOTICE),
    "N501": ("stale-artifact-removed", Severity.NOTICE),
    "N502": ("interrupted-run-recovered", Severity.NOTICE),
    "N503": ("stale-lock-removed", Severity.NOTICE),
    "N504": ("cleanup-incomplete", Severity.NOTICE),
    "N601": ("hierarchical-top-level-only", Severity.NOTICE),
    # -- INFO ----------------------------------------------------------
    "I101": ("unconnected-pin-row", Severity.INFO),
    "I201": ("non-gpio-connections", Severity.INFO),
    "I202": ("duplicate-connection", Severity.INFO),
    "I203": ("mcu-identity-matched", Severity.INFO),
    "I204": ("gpio-capable-pin-not-mapped", Severity.INFO),
}

# Processing stages, in pipeline order (used for stable sorting).
STAGES = (
    "cli", "input", "profile", "normalize", "validate", "roles",
    "naming", "preflight", "output",
)


@dataclass(frozen=True)
class Diagnostic:
    """One structured finding about a run. Unused fields stay ``None``."""

    code: str
    severity: Severity
    stage: str
    message: str
    source_file: str | None = None
    line: int | None = None
    mcu: str | None = None
    mcu_ref: str | None = None
    net: str | None = None
    raw_pin: str | None = None
    pin: str | None = None
    output_format: str | None = None
    hint: str | None = None

    @property
    def slug(self) -> str:
        return CODES[self.code][0] if self.code in CODES else "unknown"

    def to_dict(self) -> dict[str, Any]:
        """JSON form: only the populated fields, severity as its name."""
        out: dict[str, Any] = {}
        for f in fields(self):
            value = getattr(self, f.name)
            if value is None:
                continue
            out[f.name] = value.label if f.name == "severity" else value
        out["name"] = self.slug
        return out

    def format(self) -> str:
        """Single-line console form, e.g. ``ERROR [E201] line 4: ...``."""
        where = f"line {self.line}: " if self.line is not None else ""
        text = f"{self.severity.label} [{self.code}] {where}{self.message}"
        if self.hint:
            if text[-1:] not in ".!?:":
                text += "."
            text += f" Hint: {self.hint}"
        return text

    def sort_key(self) -> tuple:
        """Order that does not depend on input row order or hash seed.

        Source line is the *last* key: it is real provenance, but it must
        not decide the order of otherwise unrelated diagnostics.
        """
        stage_idx = STAGES.index(self.stage) if self.stage in STAGES else 99
        return (
            -int(self.severity), stage_idx, self.code,
            self.net or "", self.pin or "", self.raw_pin or "",
            self.output_format or "", self.message,
            self.line if self.line is not None else -1,
        )


def render(
    diagnostics: list[Diagnostic], *,
    min_severity: Severity = Severity.WARNING,
    max_severity: Severity = Severity.FATAL,
    cap: int | None = 10,
) -> list[str]:
    """Console lines for a list of diagnostics.

    At most ``cap`` lines are produced per diagnostic code, followed by one
    line saying how many were left out, so a wrong input file cannot bury
    the summary under thousands of identical messages. ``cap=None`` shows
    everything. Counts, the exit code and the JSON reports always cover
    every diagnostic regardless of the cap.
    """
    lines: list[str] = []
    shown: dict[str, int] = {}
    hidden: dict[str, int] = {}
    for diag in diagnostics:
        if not min_severity <= diag.severity <= max_severity:
            continue
        count = shown.get(diag.code, 0)
        if cap is not None and count >= cap:
            hidden[diag.code] = hidden.get(diag.code, 0) + 1
            continue
        shown[diag.code] = count + 1
        lines.append(diag.format())
    for code in sorted(hidden):
        lines.append(
            f"... {hidden[code]} more [{code}] message(s) not shown "
            f"({shown[code] + hidden[code]} total; use --verbose or "
            "--diagnostics-file to see all)"
        )
    return lines


class PinmapGenError(Exception):
    """A FATAL condition. Carries the diagnostic that describes it."""

    def __init__(self, diagnostic: Diagnostic) -> None:
        super().__init__(diagnostic.message)
        self.diagnostic = diagnostic


class DiagnosticCollector:
    """The single source of truth for what happened during one run."""

    def __init__(self, **context: Any) -> None:
        # Context (mcu, mcu_ref, source_file) is stamped onto every
        # diagnostic that does not set the field itself.
        self._context = {k: v for k, v in context.items() if v is not None}
        self._items: list[Diagnostic] = []

    def set_context(self, **context: Any) -> None:
        self._context.update(
            {k: v for k, v in context.items() if v is not None}
        )

    # -- Recording -----------------------------------------------------

    def add(
        self, code: str, message: str, *, stage: str,
        severity: Severity | None = None, **details: Any,
    ) -> Diagnostic:
        """Record a diagnostic. ``code`` must be a registered code."""
        if code not in CODES:
            msg = f"Unregistered diagnostic code: {code}"
            raise KeyError(msg)
        merged = {**self._context, **{k: v for k, v in details.items()
                                      if v is not None}}
        diag = Diagnostic(
            code=code,
            severity=severity if severity is not None else CODES[code][1],
            stage=stage,
            message=message,
            **merged,
        )
        # Exact repeats add no information (the same pin advisory is
        # reached once per net that touches the pin).
        if diag not in self._items:
            self._items.append(diag)
        return diag

    def fatal(self, code: str, message: str, *, stage: str,
              **details: Any) -> PinmapGenError:
        """Record a FATAL diagnostic and return the exception to raise."""
        return PinmapGenError(self.add(code, message, stage=stage, **details))

    def add_existing(self, diagnostic: Diagnostic) -> None:
        if diagnostic not in self._items:
            self._items.append(diagnostic)

    # -- Queries -------------------------------------------------------

    def sorted(self) -> list[Diagnostic]:
        return sorted(self._items, key=Diagnostic.sort_key)

    def __iter__(self):
        return iter(self.sorted())

    def __len__(self) -> int:
        return len(self._items)

    def __bool__(self) -> bool:
        # A collector is always "present", even while it is still empty
        # (``collector or DiagnosticCollector()`` must not replace it).
        return True

    def of(self, *severities: Severity) -> list[Diagnostic]:
        return [d for d in self.sorted() if d.severity in severities]

    def codes(self) -> list[str]:
        return [d.code for d in self.sorted()]

    def count(self, severity: Severity) -> int:
        return sum(1 for d in self._items if d.severity == severity)

    def counts(self) -> dict[str, int]:
        return {s.label.lower(): self.count(s) for s in reversed(Severity)}

    @property
    def has_fatal(self) -> bool:
        return self.count(Severity.FATAL) > 0

    def blocking(self, *, strict: bool = False) -> list[Diagnostic]:
        """Diagnostics that forbid publishing a normal output set."""
        floor = Severity.WARNING if strict else Severity.ERROR
        return [d for d in self.sorted() if d.severity >= floor]

    def exit_code(self, *, strict: bool = False) -> int:
        if self.has_fatal:
            return EXIT_FATAL
        if self.blocking(strict=strict):
            return EXIT_VALIDATION
        return EXIT_OK

    def summary(self) -> str:
        """``"2 error(s), 1 warning(s)"`` - empty when there is nothing."""
        bits = []
        for sev in (Severity.FATAL, Severity.ERROR, Severity.WARNING,
                    Severity.NOTICE):
            n = self.count(sev)
            if n:
                bits.append(f"{n} {sev.label.lower()}(s)")
        return ", ".join(bits)

    def to_list(self) -> list[dict[str, Any]]:
        return [d.to_dict() for d in self.sorted()]
