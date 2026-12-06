"""Regression tests for the 0.6.0 corrective pass.

The first 0.6.0 candidate left six behaviours that could still produce a
wrong or unexplained pin map. Each class below pins one of them:

- nRF52840 Arduino pin numbers were written although they are wrong on
  real boards (PMG-005, PMG-006) - now refused, ``E402``.
- Board labels (``D13``, ``A0``, ``LED1``...) were read as one particular
  board's pins - now refused, ``E205``.
- ``--mcu`` was never compared with what the input says the part is - now
  checked, ``E303`` / ``W307`` / ``N302`` / ``I203``.
- ``--ignore-pin`` could remove a real GPIO with only a notice - now
  refused, ``E206``.
- Non-GPIO pin lists were unverified (PMG-009) - verified against the
  manufacturers' documents, with GPIO-capable pins flagged (``I204``).
- Multi-pin nets and retained invalid artifacts were re-verified.

Expected values in this file are written out by hand from the documents
named in docs/releases/0.6.0/VERIFICATION_REPORT.md; none is computed from
the tables under test.
"""

from __future__ import annotations

import itertools
import re
import tomllib
import unittest
from types import MappingProxyType
from typing import TYPE_CHECKING

from tests.test_v060_outputs import assert_valid, header_defines, run_module
from tests.v060_support import (
    FIXTURES,
    OUTPUT_FILES,
    REPO_ROOT,
    TempDirTestCase,
    load_json,
    tree_digest,
)
from tools.pinmapgen.connections import Connection
from tools.pinmapgen.diagnostics import DiagnosticCollector
from tools.pinmapgen.emit_arduino import (
    arduino_pin_value,
    generate_arduino_with_roles,
)
from tools.pinmapgen.identity import check_identity, find_mentions
from tools.pinmapgen.profile_registry import registry
from tools.pinmapgen.profile_schema import (
    ProfileValidationError,
    validate_profile_toml,
)

if TYPE_CHECKING:
    from pathlib import Path

PROFILES_DIR = REPO_ROOT / "tools" / "pinmapgen" / "profiles"
INVALID = "pinmapgen-invalid"

BUILTIN = (
    "atmega2560", "atmega328p", "atsamd21", "atsamd51", "esp32", "esp32c3",
    "esp32s3", "nrf52840", "rp2040", "rp2350", "stm32f411", "stm32g0",
    "stm32h743",
)


def json_codes(document: dict) -> list[str]:
    return sorted(d["code"] for d in document["diagnostics"])


def diagnostic(document: dict, code: str) -> dict:
    found = [d for d in document["diagnostics"] if d["code"] == code]
    if len(found) != 1:
        message = f"expected exactly one {code}, found {len(found)}"
        raise AssertionError(message)
    return found[0]


# ---------------------------------------------------------------------------
# nRF52840 Arduino output (PMG-005, PMG-006)
# ---------------------------------------------------------------------------


class TestNrfArduinoIsRefused(TempDirTestCase):
    """No Arduino pin constant is published for an nRF52840."""

    BODY = "LED,P0.13,NRF52840-QIAA,U1\nBTN,P1.02,NRF52840-QIAA,U1\n"

    def nrf(self, *extra: str, out: Path | None = None):
        return self.generate(self.csv(self.BODY), *extra, mcu="nrf52840",
                             out=out)

    def test_default_run_is_a_validation_failure_and_writes_nothing(self):
        result = self.nrf()
        self.assertEqual(result.code, 3)
        # One diagnostic for the format, not one per pin.
        self.assertEqual(result.codes(), ["E402"])
        self.assertEqual(result.status["result"], "validation-failed")
        self.assertEqual(result.status["outputs"], "unchanged")
        self.assertEqual(tree_digest(self.out), {})

    def test_diagnostic_names_mcu_format_reason_and_workaround(self):
        result = self.nrf()
        line = next(text for text in result.stderr.splitlines()
                    if text.startswith("ERROR [E402]"))
        self.assertIn("NRF52840", line)
        self.assertIn("pinmap_arduino.h", line)
        self.assertIn("variant", line)          # the reason
        self.assertIn("--no-arduino", line)     # the workaround

    def test_strict_fails_the_same_way(self):
        result = self.nrf("--strict")
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["E402"])
        self.assertEqual(tree_digest(self.out), {})

    def test_other_formats_are_usable_when_arduino_is_left_out(self):
        result = self.nrf("--no-arduino", "--strict", "--mermaid")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertFalse((self.out / OUTPUT_FILES["arduino"]).exists())
        data = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(data["pins"], {"BTN": ["P1_02"], "LED": ["P0_13"]})
        self.assertNotIn("E402", json_codes(data))
        for name in ("micropython", "markdown", "mermaid"):
            self.assertTrue((self.out / OUTPUT_FILES[name]).is_file(), name)

    def test_previous_valid_outputs_are_not_replaced(self):
        first = self.nrf("--no-arduino")
        self.assertEqual(first.code, 0, first.stderr)
        before = tree_digest(self.out)
        second = self.nrf()
        self.assertEqual(second.code, 3)
        after = tree_digest(self.out)
        for name, digest in before.items():
            self.assertEqual(after.get(name), digest, name)
        self.assertNotIn(OUTPUT_FILES["arduino"], after)
        self.assertEqual(second.status["outputs"], "unchanged")

    def test_allow_errors_header_has_no_usable_pin_constant(self):
        result = self.nrf("--allow-errors")
        self.assertEqual(result.code, 3)
        self.assertEqual(result.status["outputs"], "invalid-artifacts")
        root = self.out / INVALID
        # Nothing at the normal output paths.
        self.assertEqual(
            [name for name in tree_digest(self.out)
             if not name.startswith(INVALID + "/")], [],
        )
        header = (root / OUTPUT_FILES["arduino"]).read_text(encoding="utf-8")
        defines = header_defines(header)
        self.assertNotIn("LED", defines)
        self.assertNotIn("BTN", defines)
        # No Nordic number (13, 34) is offered as an Arduino pin.
        self.assertNotRegex(header, r"(?m)^#define \w+ (13|34)\b")
        self.assertIn(
            '#error "PinmapGen: LED (P0_13) has no Arduino pin number '
            'for this MCU"', header,
        )
        self.assertIn(
            '#error "PinmapGen: BTN (P1_02) has no Arduino pin number '
            'for this MCU"', header,
        )
        data = load_json(root / OUTPUT_FILES["json"])
        found = diagnostic(data, "E402")
        self.assertEqual(found["severity"], "ERROR")
        self.assertEqual(found["output_format"], "arduino")
        self.assertEqual(found["stage"], "preflight")
        self.assertEqual(found["name"], "arduino-numbering-unavailable")

    def test_no_value_is_computed_for_any_nrf_pin(self):
        for pin in ("P0_00", "P0_13", "P0_31", "P1_00", "P1_15"):
            with self.subTest(pin=pin):
                self.assertIsNone(arduino_pin_value(pin, "nrf52840"))

    def test_header_rendered_directly_stops_the_build(self):
        header = generate_arduino_with_roles({
            "mcu": "nrf52840", "mcu_ref": "U1",
            "pins": {"LED": ["P0_13"]}, "differential_pairs": [],
            "metadata": {},
        })
        self.assertNotIn("#define LED", header)
        self.assertIn("#error", header)

    def test_other_families_still_get_their_numbers(self):
        cases = (("GP25", "rp2040", "25"), ("GPIO2", "esp32", "2"),
                 ("PA5", "stm32g0", "PA5"), ("PB5", "atmega328p", "13"))
        for pin, mcu, expected in cases:
            with self.subTest(mcu=mcu):
                self.assertEqual(arduino_pin_value(pin, mcu), expected)


class TestArduinoReferenceBoardIsStated(TempDirTestCase):
    """AVR/SAMD numbers are one board's: the header says which."""

    def header_for(self, mcu: str, pin: str) -> str:
        out = self.tmp / mcu
        result = self.generate(
            self.csv(f"LED,{pin},M,U1\n", name=f"{mcu}.csv"),
            "--no-micropython", mcu=mcu, out=out,
        )
        self.assertEqual(result.code, 0, result.stderr)
        return (out / OUTPUT_FILES["arduino"]).read_text(encoding="utf-8")

    def test_reference_board_named_in_the_header(self):
        cases = (("atmega328p", "PB5", "Arduino Uno"),
                 ("atmega2560", "PB7", "Arduino Mega 2560"),
                 ("atsamd21", "PA17", "Arduino Zero"))
        for mcu, pin, board in cases:
            with self.subTest(mcu=mcu):
                self.assertIn(f"Pin numbers are those of the {board}.",
                              self.header_for(mcu, pin))

    def test_no_board_claimed_where_numbers_are_the_mcu_s_own(self):
        self.assertNotIn("Pin numbers are those of",
                         self.header_for("rp2040", "GP25"))


# ---------------------------------------------------------------------------
# Board-specific aliases
# ---------------------------------------------------------------------------

# Label -> the pin it is on the reference board named in the diagnostic.
# Arduino AVR core 1.8.8 (variants/standard, variants/mega),
# ArduinoCore-samd 1.8.14 (variants/arduino_zero).
UNO_LABELS = {
    "D0": "PD0", "D1": "PD1", "D2": "PD2", "D3": "PD3", "D4": "PD4",
    "D5": "PD5", "D6": "PD6", "D7": "PD7", "D8": "PB0", "D9": "PB1",
    "D10": "PB2", "D11": "PB3", "D12": "PB4", "D13": "PB5",
    "A0": "PC0", "A1": "PC1", "A2": "PC2", "A3": "PC3", "A4": "PC4",
    "A5": "PC5",
}
MEGA_LABELS = {
    "D0": "PE0", "D1": "PE1", "D2": "PE4", "D3": "PE5", "D4": "PG5",
    "D5": "PE3", "D6": "PH3", "D7": "PH4", "D8": "PH5", "D9": "PH6",
    "D10": "PB4", "D11": "PB5", "D12": "PB6", "D13": "PB7",
    "A0": "PF0", "A1": "PF1", "A2": "PF2", "A3": "PF3", "A4": "PF4",
    "A5": "PF5", "A6": "PF6", "A7": "PF7", "A8": "PK0", "A9": "PK1",
    "A10": "PK2", "A11": "PK3", "A12": "PK4", "A13": "PK5", "A14": "PK6",
    "A15": "PK7",
}
ZERO_LABELS = {
    "D0": "PA11", "D1": "PA10", "D2": "PA14", "D3": "PA09", "D4": "PA08",
    "D5": "PA15", "D6": "PA20", "D7": "PA21", "D8": "PA06", "D9": "PA07",
    "D10": "PA18", "D11": "PA16", "D12": "PA19", "D13": "PA17",
    "A0": "PA02", "A1": "PB08", "A2": "PB09", "A3": "PA04", "A4": "PA05",
    "A5": "PB02", "SDA": "PA22", "SCL": "PA23",
}
BOARD_LABELS = {
    "atmega328p": ("Arduino Uno", UNO_LABELS),
    "atmega2560": ("Arduino Mega 2560", MEGA_LABELS),
    "atsamd21": ("Arduino Zero", ZERO_LABELS),
}

# Aliases that stay: each is a function of exactly one pin of the chip,
# whatever board it is on (manufacturers' data sheets, see the
# verification report).
SILICON_ALIASES = {
    "atmega328p": {"SCK": "PB5", "MISO": "PB4", "MOSI": "PB3", "SS": "PB2",
                   "SDA": "PC4", "SCL": "PC5"},
    "atsamd51": {"SWCLK": "PA30", "SWDIO": "PA31"},
    "esp32": {"VP": "GPIO36", "VN": "GPIO39", "DAC1": "GPIO25",
              "DAC2": "GPIO26"},
    "esp32s3": {"USB_DP": "GPIO20", "USB_DM": "GPIO19"},
    "nrf52840": {"NRST": "P0_18"},
    "rp2040": {"ADC0": "GP26", "ADC1": "GP27", "ADC2": "GP28",
               "ADC3": "GP29"},
    "stm32f411": {"SWDIO": "PA13", "SWCLK": "PA14"},
    "stm32g0": {"SWDIO": "PA13", "SWCLK": "PA14", "NRST": "PF2"},
    "stm32h743": {"SWDIO": "PA13", "SWCLK": "PA14", "TRACESWO": "PB3"},
}


class TestBoardLabelsAreRefused(TempDirTestCase):
    """A board label is never silently read as one board's pin."""

    def test_every_arduino_label_is_refused_and_names_the_board_pin(self):
        for mcu, (board, labels) in BOARD_LABELS.items():
            profile = registry.get_profile(mcu)
            for label, pin in labels.items():
                with self.subTest(mcu=mcu, label=label):
                    resolution = profile.resolve_pin(label)
                    self.assertEqual(resolution.kind, "rejected")
                    self.assertIsNone(resolution.pin)
                    self.assertIn(f"on the {board} {label} is {pin}",
                                  resolution.detail)
                    # The pin it names is a real pin the user can write.
                    explicit = profile.resolve_pin(pin)
                    self.assertEqual((explicit.kind, explicit.pin),
                                     ("gpio", pin))

    def test_other_board_labels_are_refused(self):
        cases = (
            ("atmega328p", "LED", "PB5"),
            ("nrf52840", "LED1", "P0.13"),
            ("nrf52840", "LED2", "P0.14"),
            ("atsamd51", "SDA", "PA12"),
            ("atsamd51", "SCL", "PA13"),
        )
        for mcu, label, mentioned in cases:
            with self.subTest(mcu=mcu, label=label):
                resolution = registry.get_profile(mcu).resolve_pin(label)
                self.assertEqual(resolution.kind, "rejected")
                self.assertIn(mentioned, resolution.detail)

    def test_no_builtin_profile_keeps_a_board_numbering_alias(self):
        board_name = re.compile(r"(?:[DA]\d+|LED\d*|BUILTIN.*|BTN\d*|SW\d*)")
        for mcu in BUILTIN:
            data = tomllib.loads(
                (PROFILES_DIR / f"{mcu}.toml").read_text(encoding="utf-8")
            )
            aliases = data.get("normalization", {}).get("aliases", {})
            with self.subTest(mcu=mcu):
                self.assertEqual(
                    [name for name in aliases if board_name.fullmatch(name)],
                    [],
                )
                # And the alias table is exactly the reviewed one.
                self.assertEqual(aliases, SILICON_ALIASES.get(mcu, {}))

    def test_silicon_level_aliases_still_resolve(self):
        for mcu, aliases in SILICON_ALIASES.items():
            profile = registry.get_profile(mcu)
            for alias, pin in aliases.items():
                with self.subTest(mcu=mcu, alias=alias):
                    resolution = profile.resolve_pin(alias)
                    self.assertEqual(
                        (resolution.kind, resolution.pin, resolution.method),
                        ("gpio", pin, "alias"),
                    )

    def test_cli_refuses_the_label_and_says_which_pin_to_write(self):
        source = self.csv("LED,D13,ATMEGA328P-AU,U1\nBTN,PD2,ATMEGA328P-AU,U1\n")
        result = self.generate(source, "--no-micropython", mcu="atmega328p")
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["E205"])
        self.assertIn("Arduino Uno D13 is PB5", result.stderr)
        self.assertEqual(tree_digest(self.out), {})

    def test_explicit_port_name_is_accepted(self):
        source = self.csv("LED,PB5,ATMEGA328P-AU,U1\nBTN,PD2,ATMEGA328P-AU,U1\n")
        result = self.generate(source, "--no-micropython", "--strict",
                               mcu="atmega328p")
        self.assertEqual(result.code, 0, result.stderr)
        data = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(data["pins"], {"BTN": ["PD2"], "LED": ["PB5"]})

    def test_symbol_pin_that_also_carries_the_label_resolves_by_port_name(self):
        # "PB5/D13" states the port pin itself; the label is decoration.
        profile = registry.get_profile("atmega328p")
        resolution = profile.resolve_pin("PB5/D13")
        self.assertEqual((resolution.kind, resolution.pin), ("gpio", "PB5"))

    def test_zero_label_is_refused_on_the_cli(self):
        source = self.csv("SENSE,A0,ATSAMD21G18A,U1\n")
        result = self.generate(source, "--no-micropython", mcu="atsamd21")
        self.assertEqual(result.code, 3)
        self.assertIn("E205", result.codes())
        self.assertIn("Arduino Zero A0 is PA02", result.stderr)


# ---------------------------------------------------------------------------
# MCU identity
# ---------------------------------------------------------------------------

# One orderable part number per built-in profile (manufacturers' data
# sheets and ordering tables).
OWN_PART = {
    "atmega2560": "ATMEGA2560-16AU",
    "atmega328p": "ATMEGA328P-AU",
    "atsamd21": "ATSAMD21G18A-AU",
    "atsamd51": "ATSAMD51J19A-AU",
    "esp32": "ESP32-D0WD-V3",
    "esp32c3": "ESP32-C3FH4",
    "esp32s3": "ESP32-S3-WROOM-1-N8R2",
    "nrf52840": "NRF52840-QIAA",
    "rp2040": "RP2040",
    "rp2350": "RP2350A",
    "stm32f411": "STM32F411CEU6",
    "stm32g0": "STM32G071RBT6",
    "stm32h743": "STM32H743VIT6",
}


def identity(profile: str, *texts: str, source: str = "Component column"):
    connections = [
        Connection(net=f"N{i}", pin="X", refdes="U1",
                   identity=((source, text),) if text else ())
        for i, text in enumerate(texts)
    ]
    collector = DiagnosticCollector()
    result = check_identity(profile, "U1", connections, collector)
    return result, collector


class TestMcuIdentityRecognition(unittest.TestCase):
    """What the component text does and does not establish."""

    def assert_status(self, profile, text, status, code):
        result, collector = identity(profile, text)
        self.assertEqual((result["status"], collector.codes()),
                         (status, [code]), f"{profile} / {text!r}")

    def test_every_builtin_profile_is_covered(self):
        builtin = {
            name for name in registry.list_profiles()
            if registry.get_profile_info(name).get("source") != "custom"
        }
        self.assertEqual(set(OWN_PART), builtin)
        self.assertEqual(set(BUILTIN), builtin)

    def test_own_part_number_matches(self):
        for profile, part in OWN_PART.items():
            with self.subTest(profile=profile):
                self.assert_status(profile, part, "matched", "I203")

    def test_every_other_builtin_device_is_a_definite_mismatch(self):
        for profile, other in itertools.permutations(OWN_PART, 2):
            with self.subTest(profile=profile, text=OWN_PART[other]):
                self.assert_status(profile, OWN_PART[other], "mismatch",
                                   "E303")

    def test_known_compatible_device_names_match(self):
        cases = (
            ("rp2040", "Raspberry Pi RP2040 QFN-56"),
            ("rp2040", "RP2040-B2"),
            ("rp2350", "RP2350B"),
            # RP2354A/B: RP2350A/B with flash in the package, same pinout.
            ("rp2350", "RP2354A"),
            ("rp2350", "RP2354B"),
            ("esp32", "ESP32-WROOM-32E"),
            ("esp32", "ESP32-PICO-V3"),
            # "S0WD" is an original single-core ESP32, not an S-series chip.
            ("esp32", "ESP32-S0WD"),
            ("esp32s3", "ESP32S3"),
            ("esp32c3", "ESP32-C3-MINI-1"),
            # ATmega328 and ATmega328P share one data sheet and pinout.
            ("atmega328p", "ATmega328-PU"),
            ("atmega2560", "ATmega2560V"),
            ("atsamd21", "SAMD21E18A"),
            ("stm32g0", "stm32g071rb"),
            ("nrf52840", "nRF52840-QIAA-R"),
        )
        for profile, text in cases:
            with self.subTest(profile=profile, text=text):
                self.assert_status(profile, text, "matched", "I203")

    def test_similar_names_are_not_confused(self):
        cases = (
            ("esp32", "ESP32-S3-WROOM-1", "mismatch", "E303"),
            ("esp32", "ESP32-C3-MINI-1", "mismatch", "E303"),
            ("esp32s3", "ESP32-WROOM-32E", "mismatch", "E303"),
            ("esp32c3", "ESP32-S3", "mismatch", "E303"),
            ("esp32", "ESP8266EX", "mismatch", "E303"),
            ("rp2040", "RP2350A", "mismatch", "E303"),
            ("rp2040", "RP2354B", "mismatch", "E303"),
            ("rp2350", "RP2040", "mismatch", "E303"),
            ("atmega328p", "ATMEGA2560-16AU", "mismatch", "E303"),
            ("atsamd21", "ATSAMD51J19A", "mismatch", "E303"),
            ("stm32g0", "STM32F411CEU6", "mismatch", "E303"),
            # Another manufacturer's device, with or without a profile.
            ("rp2040", "STM32F103C8T6", "mismatch", "E303"),
            ("stm32g0", "ATTINY85", "mismatch", "E303"),
            # Same family, no profile of its own: PinmapGen cannot say
            # how far the profile applies.
            ("esp32", "ESP32-S2", "uncertain", "W307"),
            ("esp32c3", "ESP32-C6", "uncertain", "W307"),
            ("stm32f411", "STM32F401CCU6", "uncertain", "W307"),
            ("stm32h743", "STM32H750VBT6", "uncertain", "W307"),
            ("stm32g0", "STM32G431KB", "uncertain", "W307"),
            ("atmega328p", "ATMEGA328PB-AU", "uncertain", "W307"),
            ("atmega2560", "ATMEGA1280", "uncertain", "W307"),
            ("atsamd51", "ATSAME51J19A", "uncertain", "W307"),
            ("nrf52840", "nRF52832", "uncertain", "W307"),
            ("nrf52840", "NRF52833", "uncertain", "W307"),
        )
        for profile, text, status, code in cases:
            with self.subTest(profile=profile, text=text):
                self.assert_status(profile, text, status, code)

    def test_text_without_a_part_number_establishes_nothing(self):
        for text in ("U1", "MCU", "M", "Raspberry Pi Pico", "MDBT50Q",
                     "microcontroller", "XRP2040", "RP20", "ESP3"):
            with self.subTest(text=text):
                self.assert_status("rp2040", text, "not-established", "N302")

    def test_missing_text_is_not_agreement(self):
        result, collector = identity("rp2040", "")
        self.assertEqual(result["status"], "not-established")
        self.assertEqual(result["evidence"], [])
        self.assertEqual(collector.codes(), ["N302"])

    def test_ambiguous_text_is_reported_as_uncertain(self):
        # The profile's device and another one in the same text.
        result, collector = identity("rp2040", "RP2040 / ESP32-WROOM-32E")
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(collector.codes(), ["W307"])
        self.assertEqual(result["recognized"],
                         ["ESP32-WROOM-32E", "RP2040"])
        # Rows of one part that disagree with each other.
        result, collector = identity("rp2040", "RP2040", "ESP32-WROOM-32E")
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(collector.codes(), ["W307"])

    def test_custom_profile_is_never_matched(self):
        result, collector = identity("my_custom_chip", "RP2040")
        self.assertEqual(result["status"], "not-established")
        self.assertEqual(collector.codes(), ["N302"])

    def test_part_number_must_start_at_a_word_boundary(self):
        self.assertEqual(find_mentions("XRP2040"), [])
        self.assertEqual(find_mentions("MYESP32"), [])
        self.assertEqual([m.profile for m in find_mentions("U1 RP2040")],
                         ["rp2040"])

    def test_exactly_one_diagnostic_and_a_complete_record(self):
        for profile, text in (("rp2040", "RP2040"), ("rp2040", "ESP32"),
                              ("rp2040", "U1"), ("esp32", "ESP32-S2"),
                              ("rp2040", "")):
            with self.subTest(text=text):
                result, collector = identity(profile, text)
                self.assertEqual(len(collector.codes()), 1)
                self.assertEqual(sorted(result),
                                 ["evidence", "recognized", "status"])
                for item in result["evidence"]:
                    self.assertEqual(sorted(item), ["source", "text"])


class TestMcuIdentityOnTheCli(TempDirTestCase):
    def test_matching_component_text_is_recorded_quietly(self):
        result = self.generate(self.csv("LED,GP1,RP2040,U1\n"), "--strict")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        data = load_json(self.out / OUTPUT_FILES["json"])
        assert_valid(self, data, "matched")
        self.assertEqual(data["metadata"]["mcu_identity"], {
            "status": "matched",
            "evidence": [{"source": "Component column", "text": "RP2040"}],
            "recognized": ["RP2040"],
        })
        self.assertIn("I203", json_codes(data))

    def test_definite_mismatch_is_an_error_and_writes_nothing(self):
        # GPIO4 is a valid name on both devices, so before this check the
        # run succeeded with RP2040 pin definitions for an ESP32 module.
        source = self.csv("LED,GPIO4,ESP32-WROOM-32E,U1\n")
        for extra in ((), ("--strict",)):
            with self.subTest(extra=extra):
                result = self.generate(source, *extra)
                self.assertEqual(result.code, 3)
                self.assertEqual(result.codes(), ["E303"])
                self.assertEqual(tree_digest(self.out), {})
        line = next(text for text in result.stderr.splitlines()
                    if text.startswith("ERROR [E303]"))
        self.assertIn("U1", line)
        self.assertIn("'ESP32-WROOM-32E' (Component column)", line)
        self.assertIn("an ESP32", line)
        self.assertIn("'rp2040'", line)
        self.assertIn("--mcu esp32", line)

    def test_mismatch_under_allow_errors_is_recorded_in_invalid_artifacts(self):
        source = self.csv("LED,GPIO4,ESP32-WROOM-32E,U1\n")
        result = self.generate(source, "--allow-errors")
        self.assertEqual(result.code, 3)
        data = load_json(self.out / INVALID / OUTPUT_FILES["json"])
        assert_valid(self, data, "mismatch")
        self.assertEqual(data["metadata"]["mcu_identity"]["status"],
                         "mismatch")
        self.assertEqual(diagnostic(data, "E303")["name"],
                         "mcu-identity-mismatch")

    def test_no_component_column_is_a_notice_and_does_not_block(self):
        source = self.csv("LED,GP1,U1\n", header="Net,Pin,RefDes")
        for extra in ((), ("--strict",)):
            with self.subTest(extra=extra):
                result = self.generate(source, *extra)
                self.assertEqual(result.code, 0, result.stderr)
                self.assertEqual(result.codes(), ["N302"])
        self.assertIn("could not be checked", result.stderr)
        data = load_json(self.out / OUTPUT_FILES["json"])
        assert_valid(self, data, "not established")
        self.assertEqual(data["metadata"]["mcu_identity"], {
            "status": "not-established", "evidence": [], "recognized": [],
        })
        self.assertEqual(data["pins"], {"LED": ["GP1"]})

    def test_reference_designator_and_names_establish_nothing(self):
        # A part called RP2040 by designator, nets and pins that mention
        # another device: none of it is evidence.
        source = self.csv("ESP32_EN,GP1,MCU,RP2040\nSTM32_RST,GP2,MCU,RP2040\n")
        result = self.generate(source, ref="RP2040")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N302"])
        data = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(data["metadata"]["mcu_identity"]["status"],
                         "not-established")
        self.assertEqual(data["metadata"]["mcu_identity"]["evidence"],
                         [{"source": "Component column", "text": "MCU"}])

    def test_related_device_is_a_warning(self):
        source = self.csv("LED,GPIO4,ESP32-S2-WROOM,U1\n")
        result = self.generate(source, mcu="esp32")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["W307"])
        strict = self.generate(source, "--strict", mcu="esp32",
                               out=self.tmp / "strict")
        self.assertEqual(strict.code, 3)
        self.assertEqual(tree_digest(self.tmp / "strict"), {})

    def test_several_mcus_in_one_input(self):
        source = self.csv(
            "LED,GP1,RP2040,U1\nBTN,GP2,RP2040,U1\n"
            "WIFI_EN,GPIO4,ESP32-WROOM-32E,U2\nSENSE,GPIO18,ESP32-WROOM-32E,U2\n"
        )
        first = self.generate(source, "--strict", mcu="rp2040", ref="U1",
                              out=self.tmp / "u1")
        self.assertEqual(first.code, 0, first.stderr)
        self.assertEqual(
            load_json(self.tmp / "u1" / OUTPUT_FILES["json"])["pins"],
            {"BTN": ["GP2"], "LED": ["GP1"]},
        )
        second = self.generate(source, "--strict", mcu="esp32", ref="U2",
                               out=self.tmp / "u2")
        self.assertEqual(second.code, 0, second.stderr)
        self.assertEqual(
            load_json(self.tmp / "u2" / OUTPUT_FILES["json"])["pins"],
            {"SENSE": ["GPIO18"], "WIFI_EN": ["GPIO4"]},
        )
        # The profile of one applied to the designator of the other.
        crossed = self.generate(source, mcu="rp2040", ref="U2",
                                out=self.tmp / "x")
        self.assertEqual(crossed.code, 3)
        self.assertEqual(crossed.codes(), ["E303"])
        self.assertEqual(tree_digest(self.tmp / "x"), {})

    def test_eagle_deviceset_is_the_evidence(self):
        fixture = FIXTURES / "eagle_module_with_top_level_mcu.sch"
        good = self.generate(fixture, mcu="rp2040", out=self.tmp / "good")
        self.assertEqual(good.code, 0, good.stderr)
        self.assertNotIn("N302", good.codes())
        identity_record = load_json(
            self.tmp / "good" / OUTPUT_FILES["json"]
        )["metadata"]["mcu_identity"]
        self.assertEqual(identity_record["status"], "matched")
        self.assertEqual(identity_record["evidence"],
                         [{"source": "part deviceset", "text": "RP2040"}])
        # GPIO2/GPIO3 exist on an ESP32 too.
        bad = self.generate(fixture, mcu="esp32", out=self.tmp / "bad")
        self.assertEqual(bad.code, 3)
        self.assertIn("E303", bad.codes())
        self.assertEqual(tree_digest(self.tmp / "bad"), {})

    def test_eagle_part_value_is_read_too(self):
        sch = self.write("value.sch", (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<eagle version="9.6.2"><drawing><schematic>\n'
            '<parts><part name="U1" library="l" deviceset="MCU48" device=""'
            ' value="STM32G071CBT6"/></parts>\n'
            '<sheets><sheet><nets>\n'
            '<net name="LED" class="0"><segment>'
            '<pinref part="U1" gate="G$1" pin="PA5"/></segment></net>\n'
            '</nets></sheet></sheets>\n'
            '</schematic></drawing></eagle>\n'
        ))
        good = self.generate(sch, "--strict", mcu="stm32g0",
                             out=self.tmp / "good")
        self.assertEqual(good.code, 0, good.stderr)
        record = load_json(
            self.tmp / "good" / OUTPUT_FILES["json"]
        )["metadata"]["mcu_identity"]
        self.assertEqual(record["status"], "matched")
        self.assertIn({"source": "part value", "text": "STM32G071CBT6"},
                      record["evidence"])
        bad = self.generate(sch, mcu="stm32f411", out=self.tmp / "bad")
        self.assertEqual(bad.code, 3)
        self.assertEqual(bad.codes(), ["E303"])


# ---------------------------------------------------------------------------
# --ignore-pin
# ---------------------------------------------------------------------------


class TestIgnorePin(TempDirTestCase):
    BODY = (
        "LED,GP1,RP2040,U1\n"       # gpio
        "BTN,GP2,RP2040,U1\n"       # gpio
        "GNDNET,GND,RP2040,U1\n"    # non_gpio
        "SHIELD,TP1,RP2040,U1\n"    # not an RP2040 pin name
    )

    def run_ignore(self, *extra: str, body: str | None = None,
                   out: Path | None = None, mcu: str = "rp2040"):
        return self.generate(self.csv(body or self.BODY), *extra, mcu=mcu,
                             out=out)

    def test_without_the_option_the_unknown_pin_is_an_error(self):
        result = self.run_ignore()
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["E201"])
        self.assertIn("--ignore-pin", result.stderr)

    def test_authorised_exclusion_is_traceable_everywhere(self):
        for mode in ((), ("--strict",)):
            with self.subTest(mode=mode):
                out = self.tmp / ("strict" if mode else "default")
                result = self.run_ignore("--ignore-pin", "TP1", *mode,
                                         out=out)
                self.assertEqual(result.code, 0, result.stderr)
                self.assertEqual(result.codes(), ["N203"])
                # Console: the diagnostic and the count.
                self.assertIn("Pin 'TP1' on net 'SHIELD'", result.stderr)
                self.assertIn(
                    "Left out at your request (--ignore-pin): 1 "
                    "connection(s)", result.stderr,
                )
                data = load_json(out / OUTPUT_FILES["json"])
                # Ledger: original net and raw pin, its own kind.
                ignored = [c for c in data["connections"]
                           if c["kind"] == "ignored"]
                self.assertEqual(
                    ignored,
                    [{"kind": "ignored", "net": "SHIELD", "raw_pin": "TP1"}],
                )
                # Accounting: counted, and the total still adds up.
                accounting = data["metadata"]["accounting"]
                self.assertEqual(accounting["ignored"], 1)
                self.assertEqual(
                    accounting["connections"],
                    sum(accounting[kind] for kind in (
                        "gpio", "non_gpio", "duplicate", "ignored",
                        "rejected")),
                )
                # Diagnostic record: where it came from.
                found = diagnostic(data, "N203")
                self.assertEqual(
                    (found["net"], found["raw_pin"], found["line"]),
                    ("SHIELD", "TP1", 5),
                )
                # The pin map itself is complete for every GPIO.
                self.assertEqual(data["pins"],
                                 {"BTN": ["GP2"], "LED": ["GP1"]})
                # The document that describes the pin map says so too.
                markdown = (out / OUTPUT_FILES["markdown"]).read_text(
                    encoding="utf-8")
                self.assertIn(
                    "**Left out with --ignore-pin:** 1 connection(s) not "
                    "in this pin map: `TP1` (net `SHIELD`)", markdown,
                )

    def test_a_gpio_cannot_be_ignored_in_any_mode(self):
        for mode in ((), ("--strict",), ("--allow-errors",)):
            with self.subTest(mode=mode):
                out = self.tmp / ("m" + "".join(mode).replace("-", ""))
                result = self.run_ignore(
                    "--ignore-pin", "GP2", "--ignore-pin", "TP1", *mode,
                    out=out,
                )
                self.assertEqual(result.code, 3)
                self.assertEqual(result.codes(), ["E206", "N203"])
                self.assertIn("refused for pin 'GP2' on net 'BTN'",
                              result.stderr)
                published = [name for name in tree_digest(out)
                             if not name.startswith(INVALID + "/")]
                self.assertEqual(published, [])
                if mode == ("--allow-errors",):
                    # Even the inspection copy keeps the GPIO in the map.
                    data = load_json(out / INVALID / OUTPUT_FILES["json"])
                    self.assertEqual(data["pins"],
                                     {"BTN": ["GP2"], "LED": ["GP1"]})
                    self.assertEqual(
                        [(c["net"], c["raw_pin"]) for c in data["connections"]
                         if c["kind"] == "ignored"],
                        [("SHIELD", "TP1")],
                    )
                    self.assertEqual(diagnostic(data, "E206")["name"],
                                     "ignore-pin-refused")
                else:
                    self.assertEqual(tree_digest(out), {})

    def test_other_spellings_of_a_gpio_are_refused_too(self):
        for spelling in ("gp2", "GPIO2", "IO2"):
            with self.subTest(spelling=spelling):
                body = f"LED,GP1,RP2040,U1\nBTN,{spelling},RP2040,U1\n"
                result = self.run_ignore("--ignore-pin", spelling, body=body,
                                         out=self.tmp / spelling)
                self.assertEqual(result.code, 3)
                self.assertEqual(result.codes(), ["E206"])

    def test_refused_board_label_and_bare_number_stay_errors(self):
        label = self.run_ignore(
            "--ignore-pin", "D13", "--no-micropython",
            body="LED,D13,ATMEGA328P-AU,U1\nBTN,PD2,ATMEGA328P-AU,U1\n",
            mcu="atmega328p", out=self.tmp / "label",
        )
        self.assertEqual(label.code, 3)
        self.assertEqual(sorted(label.codes()), ["E205", "E206"])
        number = self.run_ignore(
            "--ignore-pin", "5",
            body="LED,GP1,RP2040,U1\nBTN,5,RP2040,U1\n",
            out=self.tmp / "number",
        )
        self.assertEqual(number.code, 3)
        self.assertIn("E206", number.codes())
        self.assertEqual(tree_digest(self.tmp / "number"), {})

    def test_matching_is_the_whole_name_only(self):
        body = ("LED,GP1,RP2040,U1\nA,TP1,RP2040,U1\nB,TP10,RP2040,U1\n"
                "C,XTP1,RP2040,U1\n")
        result = self.run_ignore("--ignore-pin", "TP1", "--allow-errors",
                                 body=body)
        self.assertEqual(result.code, 3)
        self.assertEqual(sorted(result.codes()), ["E201", "E201", "N203"])
        data = load_json(self.out / INVALID / OUTPUT_FILES["json"])
        kinds = {c["raw_pin"]: c["kind"] for c in data["connections"]}
        self.assertEqual(kinds, {"GP1": "gpio", "TP1": "ignored",
                                 "TP10": "rejected", "XTP1": "rejected"})

    def test_name_is_case_insensitive_and_reported_as_written(self):
        result = self.run_ignore("--ignore-pin", "tp1")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N203"])
        data = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(
            [c["raw_pin"] for c in data["connections"]
             if c["kind"] == "ignored"], ["TP1"],
        )

    def test_name_that_matches_nothing_is_reported(self):
        result = self.run_ignore("--ignore-pin", "TP1", "--ignore-pin",
                                 "NOSUCH", "--strict")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N203", "N204"])
        self.assertIn("--ignore-pin NOSUCH matched no pin", result.stderr)

    def test_wildcards_and_empty_names_are_usage_errors(self):
        for name in ("*", "GP*", "TP?", "", "   "):
            with self.subTest(name=name):
                out = self.tmp / "usage"
                result = self.run_ignore("--ignore-pin", name, out=out)
                self.assertEqual(result.code, 2)
                self.assertEqual(result.status["result"], "usage-error")
                self.assertEqual(tree_digest(out), {})

    def test_recognised_non_gpio_pin_keeps_its_own_kind(self):
        # GND is already accounted for as non_gpio; naming it changes
        # nothing and does not turn it into an "ignored" connection.
        result = self.run_ignore("--ignore-pin", "GND", "--ignore-pin",
                                 "TP1")
        self.assertEqual(result.code, 0, result.stderr)
        data = load_json(self.out / OUTPUT_FILES["json"])
        kinds = {c["raw_pin"]: c["kind"] for c in data["connections"]}
        self.assertEqual(kinds["GND"], "non_gpio")
        self.assertEqual(kinds["TP1"], "ignored")
        self.assertEqual(data["metadata"]["accounting"]["ignored"], 1)

    def test_ignored_is_distinct_from_every_other_outcome(self):
        body = (
            "LED,GP1,RP2040,U1\n"        # gpio
            "LED,GPIO1,RP2040,U1\n"      # duplicate (same pin, same net)
            "GNDNET,GND,RP2040,U1\n"     # non_gpio
            "SHIELD,TP1,RP2040,U1\n"     # ignored
            "ODD,ZZ9,RP2040,U1\n"        # rejected
        )
        result = self.run_ignore("--ignore-pin", "TP1", "--allow-errors",
                                 body=body)
        self.assertEqual(result.code, 3)
        data = load_json(self.out / INVALID / OUTPUT_FILES["json"])
        kinds = sorted(c["kind"] for c in data["connections"])
        self.assertEqual(kinds, ["duplicate", "gpio", "ignored", "non_gpio",
                                 "rejected"])
        self.assertEqual(data["metadata"]["accounting"], {
            "connections": 5, "duplicate": 1, "gpio": 1, "ignored": 1,
            "non_gpio": 1, "rejected": 1,
        })
        # Each outcome has its own diagnostic code.
        codes = json_codes(data)
        for code in ("E201", "I201", "I202", "N203"):
            self.assertIn(code, codes)


# ---------------------------------------------------------------------------
# Non-GPIO definitions (PMG-009)
# ---------------------------------------------------------------------------

# The only non-GPIO names a built-in profile may list although the MCU can
# also use the pin as a GPIO (RP2040 datasheet table 1, RP2350 datasheet
# table 2, ESP32-C3 datasheet table 2-1). Every one of them is flagged.
QSPI = ["QSPI_SS", "QSPI_SCLK", "QSPI_SD0", "QSPI_SD1", "QSPI_SD2", "QSPI_SD3"]
GPIO_CAPABLE = {
    "rp2040": sorted(QSPI),
    "rp2350": sorted([*QSPI, "USB_DP", "USB_DM"]),
    "esp32c3": ["VDD_SPI"],
}


def load_profile_toml(name: str) -> dict:
    return tomllib.loads(
        (PROFILES_DIR / f"{name}.toml").read_text(encoding="utf-8")
    )


class TestNonGpioDefinitions(TempDirTestCase):
    def test_gpio_capable_groups_are_exactly_the_reviewed_ones(self):
        for mcu in BUILTIN:
            flagged = sorted(
                name
                for group in load_profile_toml(mcu).get("non_gpio", [])
                if "gpio_capable" in group
                for name in group.get("names", [])
            )
            with self.subTest(mcu=mcu):
                self.assertEqual(flagged, GPIO_CAPABLE.get(mcu, []))

    def test_a_flagged_group_has_no_patterns(self):
        # The note is attached to names; a pattern could widen it unseen.
        for mcu in GPIO_CAPABLE:
            for group in load_profile_toml(mcu)["non_gpio"]:
                if "gpio_capable" in group:
                    with self.subTest(mcu=mcu, names=group["names"]):
                        self.assertNotIn("patterns", group)

    def test_no_non_gpio_name_is_also_a_gpio_of_the_profile(self):
        for mcu in BUILTIN:
            profile = registry.get_profile(mcu)
            for group in load_profile_toml(mcu).get("non_gpio", []):
                for name in group.get("names", []):
                    with self.subTest(mcu=mcu, name=name):
                        self.assertEqual(profile.resolve_pin(name).kind,
                                         "non_gpio")
                        self.assertNotIn(name.upper(), profile.pins)

    def test_use_of_a_gpio_capable_pin_is_reported(self):
        cases = (
            ("rp2040", "RP2040", "CS,QSPI_SS,{c},U1\nD0,QSPI_SD0,{c},U1\n",
             ["QSPI_SD0 (net 'D0')", "QSPI_SS (net 'CS')"]),
            ("rp2350", "RP2350A", "DP,USB_DP,{c},U1\n",
             ["USB_DP (net 'DP')"]),
            ("esp32c3", "ESP32-C3", "FLASH_PWR,VDD_SPI,{c},U1\n",
             ["VDD_SPI (net 'FLASH_PWR')"]),
        )
        for mcu, component, rows, mentions in cases:
            with self.subTest(mcu=mcu):
                first_gpio = {"rp2040": "GP1", "rp2350": "GP1",
                              "esp32c3": "GPIO4"}[mcu]
                body = (f"LED,{first_gpio},{component},U1\n"
                        + rows.format(c=component))
                out = self.tmp / mcu
                result = self.generate(self.csv(body, name=f"{mcu}.csv"),
                                       "--strict", mcu=mcu, out=out)
                self.assertEqual(result.code, 0, result.stderr)
                data = load_json(out / OUTPUT_FILES["json"])
                found = [d for d in data["diagnostics"]
                         if d["code"] == "I204"]
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["severity"], "INFO")
                for mention in mentions:
                    self.assertIn(mention, found[0]["message"])
                self.assertEqual(data["pins"], {"LED": [first_gpio]})

    def test_dedicated_pins_raise_no_gpio_capable_report(self):
        body = ("LED,GP1,RP2040,U1\nG,GND,RP2040,U1\nV,IOVDD,RP2040,U1\n"
                "X,XIN,RP2040,U1\nR,RUN,RP2040,U1\nD,USB_DP,RP2040,U1\n")
        result = self.generate(self.csv(body), "--strict")
        self.assertEqual(result.code, 0, result.stderr)
        data = load_json(self.out / OUTPUT_FILES["json"])
        self.assertNotIn("I204", json_codes(data))
        self.assertEqual(data["metadata"]["accounting"]["non_gpio"], 5)

    def test_esp32c3_gpio11_is_not_dropped_silently_under_either_name(self):
        # ESP32-C3 datasheet table 2-1, pin 18: VDD_SPI, reconfigurable
        # as GPIO11. The profile does not define GPIO11, so the supply
        # name is accounted for with a report and the GPIO name is an
        # error - neither disappears quietly.
        profile = registry.get_profile("esp32c3")
        supply = profile.resolve_pin("VDD_SPI")
        self.assertEqual(supply.kind, "non_gpio")
        self.assertIn("GPIO11", supply.detail)
        self.assertEqual(profile.resolve_pin("GPIO11").kind, "unknown")
        result = self.generate(
            self.csv("LED,GPIO4,ESP32-C3,U1\nX,GPIO11,ESP32-C3,U1\n"),
            mcu="esp32c3",
        )
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["E201"])

    def test_gpio_capable_must_be_a_non_empty_sentence(self):
        source = (PROFILES_DIR / "rp2040.toml").read_text(encoding="utf-8")
        marker = 'gpio_capable = "'
        self.assertEqual(source.count(marker), 1)
        start = source.index(marker)
        end = source.index("\n", start)
        for replacement in ('gpio_capable = ""', "gpio_capable = true",
                            'gpio_capable = "   "'):
            with self.subTest(replacement=replacement):
                broken = self.write(
                    "broken/rp2040.toml",
                    source[:start] + replacement + source[end:],
                )
                with self.assertRaises(ProfileValidationError):
                    validate_profile_toml(
                        tomllib.loads(broken.read_text(encoding="utf-8")),
                        broken,
                    )

    def test_stm32g0_has_no_boot1_pin(self):
        # ST DS12232 Rev 5, table 12: nBOOT1 is an option bit; PB2 is an
        # ordinary I/O. 0.6.0 as first written read BOOT1 as PB2.
        profile = registry.get_profile("stm32g0")
        boot1 = profile.resolve_pin("BOOT1")
        self.assertEqual((boot1.kind, boot1.pin), ("rejected", None))
        self.assertIn("PB2", boot1.detail)
        self.assertNotIn("BOOT1", load_profile_toml("stm32g0")
                         ["normalization"]["aliases"])
        result = self.generate(
            self.csv("LED,PB2,STM32G071RBT6,U1\n"), "--strict",
            mcu="stm32g0",
        )
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        data = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(data["metadata"]["special_pins_used"], [])
        self.assertNotIn("PB2", data["metadata"]["special_functions_short"])

    def test_stm32g0_reset_and_boot0_are_io_pins_not_dedicated(self):
        # Same table: "PF2 - NRST" and "PA14-BOOT0" are I/O pins.
        profile = registry.get_profile("stm32g0")
        cases = {"PF2-NRST": "PF2", "NRST": "PF2", "PA14-BOOT0": "PA14"}
        for raw, pin in cases.items():
            with self.subTest(raw=raw):
                resolution = profile.resolve_pin(raw)
                self.assertEqual((resolution.kind, resolution.pin),
                                 ("gpio", pin))

    def test_atmega328p_reset_and_crystal_pins_are_port_pins(self):
        # Microchip DS40002061B section 1.1: PC6/RESET, PB6/XTAL1 and
        # PB7/XTAL2 are port pins; a bare function name is not treated as
        # a dedicated pin and so is never dropped without a diagnostic.
        profile = registry.get_profile("atmega328p")
        for raw, pin in (("PC6/RESET", "PC6"), ("PB6/XTAL1", "PB6"),
                         ("PB7/XTAL2", "PB7")):
            with self.subTest(raw=raw):
                resolution = profile.resolve_pin(raw)
                self.assertEqual((resolution.kind, resolution.pin),
                                 ("gpio", pin))
        for name in ("RESET", "XTAL1", "XTAL2", "ADC6", "ADC7"):
            with self.subTest(name=name):
                self.assertEqual(profile.resolve_pin(name).kind, "unknown")
        for name in ("VCC", "GND", "AVCC", "AREF"):
            with self.subTest(name=name):
                self.assertEqual(profile.resolve_pin(name).kind, "non_gpio")

    def test_atmega2560_dedicated_pins(self):
        # Atmel 2549Q sections 2.3.1-2.3.18: these are separate pins.
        profile = registry.get_profile("atmega2560")
        for name in ("VCC", "GND", "RESET", "XTAL1", "XTAL2", "AVCC",
                     "AREF"):
            with self.subTest(name=name):
                self.assertEqual(profile.resolve_pin(name).kind, "non_gpio")

    def test_pico_board_pins_have_their_own_category(self):
        # Raspberry Pi Pico datasheet section 2.1: pins of the board.
        for mcu in ("rp2040", "rp2350"):
            profile = registry.get_profile(mcu)
            for name in ("VBUS", "VSYS", "3V3_EN", "3V3", "ADC_VREF",
                         "AGND"):
                with self.subTest(mcu=mcu, name=name):
                    resolution = profile.resolve_pin(name)
                    self.assertEqual(
                        (resolution.kind, resolution.category),
                        ("non_gpio", "board_power"),
                    )

    def test_a_pin_is_never_left_out_because_of_its_net_name(self):
        # Nets called GND / 3V3 / VBUS on real GPIOs stay in the pin map.
        body = ("GND,GP1,RP2040,U1\n3V3,GP2,RP2040,U1\nVBUS,GP3,RP2040,U1\n"
                "RESET,GP4,RP2040,U1\n")
        result = self.generate(self.csv(body), "--allow-errors")
        root = self.out if result.code == 0 else self.out / INVALID
        data = load_json(root / OUTPUT_FILES["json"])
        self.assertEqual(
            sorted((c["net"], c["kind"], c.get("pin"))
                   for c in data["connections"]),
            [("3V3", "gpio", "GP2"), ("GND", "gpio", "GP1"),
             ("RESET", "gpio", "GP4"), ("VBUS", "gpio", "GP3")],
        )
        self.assertEqual(data["metadata"]["accounting"]["gpio"], 4)

    def test_every_profile_records_what_it_was_checked_against(self):
        for mcu in BUILTIN:
            text = (PROFILES_DIR / f"{mcu}.toml").read_text(encoding="utf-8")
            with self.subTest(mcu=mcu):
                self.assertIn("# Checked on 2026-12-06 (0.6.0 corrective "
                              "pass) against:", text)
                self.assertNotIn("NOT fetched", text)
                self.assertNotIn("not verified against", text)


# ---------------------------------------------------------------------------
# Multi-pin nets
# ---------------------------------------------------------------------------


class TestMultiPinNets(TempDirTestCase):
    ROWS = (
        "BUS,GP10,RP2040,U1",
        "LED,GP1,RP2040,U1",
        "BUS,GP2,RP2040,U1",
        "BUS_1,GP5,RP2040,U1",
        "BUS,GP3,RP2040,U1",
        "SENSE,GP27,RP2040,U1",
        "SENSE,GP26,RP2040,U1",
    )
    PINS = MappingProxyType({
        "BUS": ["GP2", "GP3", "GP10"], "BUS_1": ["GP5"],
        "LED": ["GP1"], "SENSE": ["GP26", "GP27"],
    })

    def run_rows(self, rows, *extra: str, out: Path):
        return self.generate(self.csv("\n".join(rows) + "\n"), "--mermaid",
                             *extra, out=out)

    def test_every_pin_is_represented_in_every_output(self):
        result = self.run_rows(self.ROWS, out=self.out)
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["W305", "W305", "N301"])
        data = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(data["pins"], self.PINS)
        identifiers = data["identifiers"]
        # One identifier per pin, all distinct, in pin order.
        flat: dict[str, str] = {}
        for net, pins in self.PINS.items():
            names = identifiers[net]
            names = [names] if isinstance(names, str) else names
            self.assertEqual(len(names), len(pins), net)
            flat.update(zip(names, pins, strict=True))
        self.assertEqual(len(flat), 7)
        expected_numbers = {name: pin[2:] for name, pin in flat.items()}
        header = (self.out / OUTPUT_FILES["arduino"]).read_text(
            encoding="utf-8")
        defines = header_defines(header)
        module = run_module(self.out / OUTPUT_FILES["micropython"])
        for name, number in expected_numbers.items():
            with self.subTest(identifier=name):
                self.assertEqual(defines[name], number)
                self.assertEqual(module[name], int(number))
        # No single constant stands for a whole multi-pin net.
        for net in ("BUS", "SENSE"):
            self.assertNotIn(net, defines)
            self.assertNotIn(net, module)
        markdown = (self.out / OUTPUT_FILES["markdown"]).read_text(
            encoding="utf-8")
        self.assertIn("| `BUS` | GP2, GP3, GP10 |", markdown)
        self.assertIn("| `SENSE` | GP26, GP27 |", markdown)
        mermaid = (self.out / OUTPUT_FILES["mermaid"]).read_text(
            encoding="utf-8")
        # Same (natural) pin order as every other output.
        self.assertIn("BUS<br/>GP2, GP3, GP10", mermaid)
        self.assertIn("SENSE<br/>GP26, GP27", mermaid)

    def test_result_does_not_depend_on_row_order(self):
        def content(out: Path) -> dict[str, str]:
            keep = {}
            for name in ("arduino", "micropython", "markdown", "mermaid"):
                text = (out / OUTPUT_FILES[name]).read_text(encoding="utf-8")
                # The banner identifies the input file's bytes, which do
                # differ; everything else must be identical.
                keep[name] = "\n".join(
                    line for line in text.splitlines()
                    if "Generation" not in line and "Source" not in line
                    and "Generated" not in line
                )
            return keep

        orders = [self.ROWS, tuple(reversed(self.ROWS)),
                  self.ROWS[3:] + self.ROWS[:3], tuple(sorted(self.ROWS))]
        results = []
        for index, rows in enumerate(orders):
            out = self.tmp / f"order{index}"
            result = self.run_rows(rows, out=out)
            self.assertEqual(result.code, 0, result.stderr)
            data = load_json(out / OUTPUT_FILES["json"])
            results.append((data["pins"], data["identifiers"],
                            data["connections"], content(out)))
        for other in results[1:]:
            self.assertEqual(other, results[0])

    def test_indexed_name_never_collides_with_another_net(self):
        result = self.run_rows(self.ROWS, out=self.out)
        data = load_json(self.out / OUTPUT_FILES["json"])
        names: list[str] = []
        for value in data["identifiers"].values():
            names.extend([value] if isinstance(value, str) else value)
        self.assertEqual(len(names), len(set(names)))
        # The net really named BUS_1 keeps its own name.
        self.assertEqual(data["identifiers"]["BUS_1"], "BUS_1")
        self.assertIn("N301", result.codes())

    def test_strict_blocks_a_multi_pin_net(self):
        result = self.run_rows(self.ROWS, "--strict", out=self.out)
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes().count("W305"), 2)
        self.assertEqual(tree_digest(self.out), {})


# ---------------------------------------------------------------------------
# Retained invalid artifacts
# ---------------------------------------------------------------------------


class TestRetainedInvalidArtifacts(TempDirTestCase):
    """``pinmapgen-invalid/`` is kept, labelled, and never the result."""

    def setUp(self) -> None:
        super().setUp()
        self.bad = self.csv("LED,GP1,RP2040,U1\nBAD,ZZ9,RP2040,U1\n",
                            name="bad.csv")
        self.good = self.csv("LED,GP1,RP2040,U1\nBTN,GP2,RP2040,U1\n",
                             name="good.csv")
        failed = self.generate(self.bad, "--allow-errors")
        self.assertEqual(failed.code, 3)
        self.kept = {
            name: digest for name, digest in tree_digest(self.out).items()
            if name.startswith(INVALID + "/")
        }
        self.assertTrue(self.kept)

    def test_a_later_successful_run_keeps_them_and_says_whose_they_are(self):
        result = self.generate(self.good)
        self.assertEqual(result.code, 0, result.stderr)
        after = tree_digest(self.out)
        # Nothing was deleted or rewritten.
        for name, digest in self.kept.items():
            self.assertEqual(after.get(name), digest, name)
        note = next(line for line in result.stdout.splitlines()
                    if line.startswith("Note: "))
        self.assertIn(INVALID, note)
        self.assertIn("earlier --allow-errors run", note)
        self.assertIn("not part of this result", note)
        self.assertEqual(result.status["outputs"], "published")

    def test_no_note_when_there_is_nothing_retained(self):
        result = self.generate(self.good, out=self.tmp / "clean")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertNotIn("Note: ", result.stdout)

    def test_current_outputs_do_not_refer_to_the_retained_ones(self):
        self.generate(self.good)
        manifest = load_json(self.out / "pinmaps" / "pinmap.manifest.json")
        self.assertEqual(
            [name for name in manifest["files"] if INVALID in name], [],
        )
        current = load_json(self.out / OUTPUT_FILES["json"])
        retained = load_json(self.out / INVALID / OUTPUT_FILES["json"])
        # Provenance tells the two apart: different input, different id.
        self.assertNotEqual(current["generation"]["id"],
                            retained["generation"]["id"])
        self.assertNotEqual(current["source"]["sha256"],
                            retained["source"]["sha256"])
        self.assertEqual(retained["source"]["name"], "bad.csv")
        self.assertEqual(current["source"]["name"], "good.csv")

    def test_every_retained_file_is_labelled_and_unusable(self):
        root = self.out / INVALID
        for name in ("arduino", "micropython", "markdown"):
            with self.subTest(name=name):
                text = (root / OUTPUT_FILES[name]).read_text(encoding="utf-8")
                self.assertIn("INVALID", text)
        self.assertIn("#error", (root / OUTPUT_FILES["arduino"]).read_text(
            encoding="utf-8"))
        with self.assertRaises(RuntimeError):
            run_module(root / OUTPUT_FILES["micropython"])


if __name__ == "__main__":
    unittest.main()
