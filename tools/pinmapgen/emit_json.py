"""
JSON Emitter for PinmapGen.

Generates canonical pinmap.json files with role metadata.
"""

import json
import sys
from pathlib import Path
from typing import Any

from . import __version__, get_build_datetime
from .naming import identifier_map
from .provenance import JSON_SCHEMA_VERSION
from .roles import analyze_roles


def emit_json(canonical_dict: dict[str, Any], output_path: Path | str) -> None:
    """
    Generate canonical pinmap.json file from canonical dictionary with role metadata.

    Args:
        canonical_dict: Canonical pinmap dictionary with pins and differential pairs
        output_path: Path to output JSON file
    """
    # Ensure we have a Path object
    if isinstance(output_path, str):
        output_path = Path(output_path)

    # Create output directory if it doesn't exist
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Validate canonical dict structure before emitting. Reported on
    # stderr like every other diagnostic (warnings.warn deduplicates and
    # routes through the warning filters, which made these easy to miss
    # and inconsistent with the rest of the tool).
    errors = validate_canonical_dict(canonical_dict)
    for err in errors:
        print(f"Warning: canonical dict validation: {err}", file=sys.stderr)

    # Start with a copy of the canonical dictionary (defensive: never
    # mutate the caller's structures).
    output_data = canonical_dict.copy()
    output_data["differential_pairs"] = list(
        canonical_dict.get("differential_pairs", [])
    )

    # Analyze roles for enhanced metadata
    if "pins" in canonical_dict:
        # Convert canonical pins format to role analyzer format
        pins_for_analysis = {}
        for net_name, pin_list in canonical_dict["pins"].items():
            pins_for_analysis[net_name] = {
                "pin": pin_list[0] if pin_list else "UNKNOWN",
                "component": canonical_dict.get("mcu", "UNKNOWN"),
                "ref_des": canonical_dict.get("mcu_ref", "UNKNOWN"),
            }

        pin_infos, bus_groups = analyze_roles(pins_for_analysis)

        # Enhance pin data with role information while preserving list format
        enhanced_pins = {}
        for pin_info in pin_infos:
            enhanced_pins[pin_info.net_name] = canonical_dict["pins"][pin_info.net_name]

        output_data["pins"] = enhanced_pins

        # Add role metadata separately so canonical pins schema is preserved
        output_data["pin_roles"] = {}
        for pin_info in pin_infos:
            output_data["pin_roles"][pin_info.net_name] = {
                "role": pin_info.role.value,
                "bus_group": pin_info.bus_group,
                "description": pin_info.description,
            }

        # Add bus groupings
        output_data["bus_groups"] = {}
        for group_name, pins in bus_groups.items():
            output_data["bus_groups"][group_name] = [pin.net_name for pin in pins]

        # differential_pairs stays exactly as the canonical detector
        # produced it - one source of truth, one schema.

        # The constant each net gets in the firmware outputs: a string for
        # a single-pin net, a list (one indexed constant per pin, in the
        # order of the net's pin list) for a multi-pin net.
        output_data["identifiers"] = identifier_map(canonical_dict["pins"])[0]

    # Contract version of this document (see docs/pinmap.schema.json).
    output_data.setdefault("schema_version", JSON_SCHEMA_VERSION)

    # Add generation metadata
    output_data["generated"] = {
        "timestamp": get_build_datetime().isoformat(),
        "generator": "PinmapGen",
        "version": __version__,
        "features": [
            "role_inference", "bus_groups", "differential_pairs",
            "connections", "diagnostics", "identifiers", "provenance",
        ],
    }

    # Write JSON file with pretty formatting and stable key ordering
    with output_path.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(output_data, f, indent=2, ensure_ascii=False, sort_keys=True)
        f.write("\n")  # Add trailing newline


def validate_canonical_dict(canonical_dict: dict[str, Any]) -> list[str]:
    """
    Validate canonical dictionary structure.

    Args:
        canonical_dict: Canonical pinmap dictionary

    Returns:
        List of validation error messages (empty if valid)
    """
    errors = []

    # Check required top-level keys
    required_keys = {"mcu", "pins", "differential_pairs", "metadata"}
    missing_keys = required_keys - set(canonical_dict.keys())
    if missing_keys:
        errors.append(f"Missing required keys: {missing_keys}")

    # Validate pins structure
    if "pins" in canonical_dict:
        pins = canonical_dict["pins"]
        if not isinstance(pins, dict):
            errors.append("'pins' must be a dictionary")
        else:
            for net_name, pin_list in pins.items():
                if not isinstance(pin_list, list):
                    errors.append(f"Pin list for net '{net_name}' must be a list")
                elif not pin_list:
                    errors.append(f"Pin list for net '{net_name}' is empty")

    # Validate differential pairs structure
    if "differential_pairs" in canonical_dict:
        diff_pairs = canonical_dict["differential_pairs"]
        if not isinstance(diff_pairs, list):
            errors.append("'differential_pairs' must be a list")
        else:
            for i, pair in enumerate(diff_pairs):
                if not isinstance(pair, dict):
                    errors.append(f"Differential pair {i} must be a dictionary")
                elif not all(key in pair for key in ["positive", "negative"]):
                    errors.append(
                        f"Differential pair {i} missing 'positive' or 'negative' key"
                    )

    return errors
