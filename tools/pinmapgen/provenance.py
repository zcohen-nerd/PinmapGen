"""Provenance for generated artifacts.

Every artifact of one generation carries the same *generation id*, plus the
digests needed to tie it back to its inputs:

- ``source.sha256``: digest of the input file's bytes. Changes whenever
  the file changes, including when rows are merely reordered.
- ``source.connectivity_sha256``: digest of the *meaning* of the input -
  the sorted set of mapped and non-GPIO connections. Two inputs that
  describe the same connectivity share this digest regardless of row
  order, column order, delimiter or quoting.
- ``profile.sha256``: digest of the MCU profile definition used.

No absolute paths or machine names are recorded.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from . import __version__, get_build_datetime
from .naming import comment_text

JSON_SCHEMA_VERSION = "1.0"
MANIFEST_SCHEMA = "pinmapgen-manifest/1"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path | str) -> str:
    return sha256_bytes(Path(path).read_bytes())


def connectivity_digest(canonical: dict[str, Any]) -> str:
    """Digest of the canonical connectivity (order-independent)."""
    lines = [f"mcu\t{canonical.get('mcu', '')}"]
    for entry in canonical.get("connections", []):
        kind = entry.get("kind")
        if kind == "gpio":
            lines.append(f"gpio\t{entry['net']}\t{entry['pin']}")
        elif kind == "non_gpio":
            lines.append(
                f"non_gpio\t{entry['net']}\t{entry['raw_pin'].strip().upper()}"
            )
    if len(lines) == 1:  # library callers without a ledger
        for net, pins in canonical.get("pins", {}).items():
            lines.extend(f"gpio\t{net}\t{pin}" for pin in pins)
    body = "\n".join([lines[0], *sorted(set(lines[1:]))])
    return sha256_bytes(body.encode("utf-8"))


def profile_provenance(profile: Any) -> dict[str, Any]:
    """Identity and content digest of the profile that was used."""
    info: dict[str, Any] = {"name": profile.mcu_name.lower()}
    for attr in ("display_name", "family"):
        value = getattr(profile, attr, None)
        if value:
            info[attr] = value
    toml_path = getattr(profile, "_toml_path", None)
    if toml_path is not None:
        builtin_dir = Path(__file__).resolve().parent / "profiles"
        info["origin"] = (
            "builtin" if Path(toml_path).resolve().parent == builtin_dir
            else "custom"
        )
        # Newline-normalized, so the digest identifies the profile's
        # content and not how a checkout or archive stored its line ends.
        info["sha256"] = sha256_bytes(
            Path(toml_path).read_bytes().replace(b"\r\n", b"\n")
        )
        config = getattr(profile, "_config", {})
        schema_version = config.get("profile", {}).get("schema_version")
        if schema_version is not None:
            info["schema_version"] = schema_version
    else:
        info["origin"] = "python"
    return info


def attach_provenance(
    canonical: dict[str, Any],
    *,
    source_path: Path | str | None,
    source_format: str | None,
    profile: Any,
    options: dict[str, Any],
    valid: bool,
    status: str,
) -> None:
    """Record source, profile and generation identity on the canonical dict."""
    source: dict[str, Any] = {
        "connectivity_sha256": connectivity_digest(canonical),
    }
    if source_format:
        source["format"] = source_format
    if source_path is not None:
        source["name"] = Path(source_path).name
        source["sha256"] = sha256_file(source_path)
    canonical["source"] = source
    canonical["profile"] = profile_provenance(profile)

    timestamp = get_build_datetime().isoformat()
    identity = json.dumps(
        {
            "source": source,
            "profile": canonical["profile"],
            "options": options,
            "version": __version__,
            "timestamp": timestamp,
            "valid": valid,
        },
        sort_keys=True,
    )
    canonical["generation"] = {
        "id": sha256_bytes(identity.encode("utf-8"))[:16],
        "valid": valid,
        "status": status,
        "options": options,
    }
    canonical["schema_version"] = JSON_SCHEMA_VERSION


INVALID_NOTICE = (
    "INVALID - this pin map FAILED validation and was written only because "
    "--allow-errors was given. Do not build firmware from it."
)


def is_invalid(canonical: dict[str, Any]) -> bool:
    return canonical.get("generation", {}).get("valid") is False


def banner_lines(canonical: dict[str, Any]) -> list[str]:
    """Plain-text provenance lines for the header of a generated file."""
    lines = [f"Generator: PinmapGen {__version__}"]
    generation = canonical.get("generation")
    if generation:
        lines.append(f"Generation: {generation['id']}")
    source = canonical.get("source", {})
    if source.get("name"):
        lines.append(
            f"Source: {comment_text(source['name'])} "
            f"(sha256 {source['sha256'][:16]})"
        )
    profile = canonical.get("profile", {})
    if profile.get("name"):
        digest = (
            f", sha256 {profile['sha256'][:16]}" if profile.get("sha256")
            else ""
        )
        lines.append(
            f"Profile: {comment_text(profile['name'])} "
            f"({comment_text(profile.get('origin', '?'))}"
            f"{digest})"
        )
    if canonical.get("mcu_ref"):
        lines.append(
            f"MCU reference: {comment_text(canonical['mcu_ref'])}"
        )
    if is_invalid(canonical):
        lines.append(INVALID_NOTICE)
    return lines
