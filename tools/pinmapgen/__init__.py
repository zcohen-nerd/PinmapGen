# PinmapGen Core Package

import os
import sys
from datetime import UTC, datetime

# ── Single source of truth for the package version ──────────────────────────
# Everything that reports or stamps a version (the CLI ``--version``, the JSON
# and Markdown emitters, the release-workflow guard) reads ``__version__`` from
# here. For an installed copy it comes from the package metadata, so it can
# never disagree with ``pyproject.toml``. ``_FALLBACK_VERSION`` is used only for
# a plain source checkout that was never ``pip install``-ed; the release
# workflow fails if it drifts from ``pyproject.toml``.
_FALLBACK_VERSION = "0.6.0"


def _resolve_version() -> str:
    try:
        from importlib.metadata import PackageNotFoundError, version

        return version("pinmapgen")
    except PackageNotFoundError:
        return _FALLBACK_VERSION


__version__ = _resolve_version()

# One generation = one timestamp. The CLI pins the build time for the
# duration of a run so every artifact (and the generation id) is stamped
# identically even when the clock ticks over mid-run.
_pinned_datetime: datetime | None = None


def pin_build_datetime() -> datetime:
    """Fix the build timestamp until :func:`unpin_build_datetime`."""
    global _pinned_datetime  # noqa: PLW0603
    _pinned_datetime = None
    _pinned_datetime = get_build_datetime()
    return _pinned_datetime


def unpin_build_datetime() -> None:
    global _pinned_datetime  # noqa: PLW0603
    _pinned_datetime = None


def get_build_datetime() -> datetime:
    """Return build timestamp, respecting SOURCE_DATE_EPOCH for reproducible builds.

    When the ``SOURCE_DATE_EPOCH`` environment variable is set (integer seconds
    since the Unix epoch), the returned datetime is derived from that value,
    guaranteeing deterministic output.  Otherwise ``datetime.now(UTC)`` is used.

    A value that is not a valid integer (empty string, garbage left over
    from another tool) is ignored with a warning rather than crashing the
    run - the variable is a build-metadata convention, not user input we
    control.
    """
    if _pinned_datetime is not None:
        return _pinned_datetime
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch is not None:
        try:
            return datetime.fromtimestamp(int(epoch), tz=UTC)
        except (ValueError, OverflowError, OSError):
            print(
                f"Warning: ignoring invalid SOURCE_DATE_EPOCH value "
                f"{epoch!r} (expected integer seconds since the epoch)",
                file=sys.stderr,
            )
    return datetime.now(UTC)


def get_build_timestamp() -> str:
    """Return the shared human-readable timestamp for generated file headers.

    Every text emitter uses this one format so the same run stamps every
    output identically (pinmap.json keeps machine-readable ISO-8601).
    """
    return get_build_datetime().strftime("%Y-%m-%d %H:%M:%S UTC")
