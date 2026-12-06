"""0.6.0 - the input is read faithfully or the run fails visibly.

Covers PMG-001/038 (CSV correctness), PMG-002 (pin name vs package pad),
PMG-003 (guessing normalization), PMG-004 (RP2350 containment), PMG-009
(non-GPIO pins), PMG-028 (profile pin-name containment), PMG-039/040
(EAGLE XML) and PMG-047 (dialects that state themselves).
"""

from __future__ import annotations

import contextlib
import io
import json
import time
import unittest

from tests.v060_support import (
    FIXTURES,
    OUTPUT_FILES,
    REPO_ROOT,
    TempDirTestCase,
    load_json,
    run_cli,
    tree_digest,
)
from tools.pinmapgen import bom_csv, eagle_sch
from tools.pinmapgen.diagnostics import DiagnosticCollector, PinmapGenError
from tools.pinmapgen.profile_registry import registry

PROFILES_WITHOUT_CATCH_ALL = (
    "atmega2560", "atmega328p", "atsamd21", "atsamd51",
    "stm32f411", "stm32g0", "stm32h743",
)


class TestCsvRecords(TempDirTestCase):
    """PMG-001 / PMG-038: no record is dropped or rewritten in silence."""

    def pins(self) -> dict:
        return load_json(self.out / OUTPUT_FILES["json"])["pins"]

    def test_stray_quote_fails_the_run_and_names_the_line(self):
        source = self.csv(
            'LED,GP1,RP2040,U1\n'
            '"BAD,GP2,RP2040,U1\n'      # opening quote never closed
            'X,GP3,RP2040,U1\n'
            'Y,GP4,RP2040,U1\n'
        )
        result = self.generate(source)
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["E101"])
        self.assertIn("line 3", result.stderr)
        self.assertNotIn("generated", result.stdout.lower().split("pinmapgen-status")[0])
        self.assertEqual(tree_digest(self.out), {})

    def test_quote_inside_an_unquoted_field_is_kept_as_data(self):
        # A quote that does not open the field is an ordinary character
        # (an inch mark, say). It must neither swallow rows nor be dropped:
        # the net keeps its exact name and every row is accounted for.
        source = self.csv(
            'LED,GP1,RP2040,U1\nSIG"X,GP2,RP2040,U1\nBTN,GP3,RP2040,U1\n'
        )
        result = self.generate(source, "--mermaid")
        self.assertEqual(result.code, 0, result.stderr)
        data = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(
            data["pins"], {"LED": ["GP1"], 'SIG"X': ["GP2"], "BTN": ["GP3"]},
        )
        self.assertEqual(data["identifiers"]['SIG"X'], "SIG_X")
        # ... and the quote cannot break out of any generated artifact.
        header = (self.out / OUTPUT_FILES["arduino"]).read_text(encoding="utf-8")
        self.assertIn("#define SIG_X 2", header)
        module = (self.out / OUTPUT_FILES["micropython"]).read_text(
            encoding="utf-8")
        compile(module, "pinmap_micropython.py", "exec")
        self.assertIn("SIG_X = 2", module)

    def test_line_break_inside_an_identifier_is_refused(self):
        source = self.csv('"LINE1\nLINE2",GP1,RP2040,U1\nOK,GP2,RP2040,U1\n')
        result = self.generate(source)
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["E104"])
        self.assertIn("lines 2-3", result.stderr)
        self.assertEqual(tree_digest(self.out), {})

    def test_line_break_in_a_descriptive_column_is_harmless(self):
        source = self.csv('LED,GP1,"RP2040\n(QFN-56)",U1\nBTN,GP2,RP2040,U1\n')
        result = self.generate(source)
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(self.pins(), {"BTN": ["GP2"], "LED": ["GP1"]})

    def test_quoted_delimiters_and_doubled_quotes_are_data(self):
        source = self.csv(
            '"MOTOR, LEFT",GP1,"MCU ""main""",U1\nBTN,GP2,RP2040,U1\n'
        )
        result = self.generate(source)
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(
            self.pins(), {"BTN": ["GP2"], "MOTOR, LEFT": ["GP1"]}
        )

    def test_extra_field_is_an_error_because_columns_cannot_be_trusted(self):
        source = self.csv("LED,GP1,RP2040,U1\nMOTOR,LEFT,GP2,RP2040,U1\n")
        result = self.generate(source)
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["E102"])
        self.assertIn("line 3", result.stderr)

    def test_incomplete_mcu_row_is_an_error(self):
        source = self.csv("LED,GP1,RP2040,U1\nLOST,,RP2040,U1\n")
        result = self.generate(source)
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["E103"])

    def test_incomplete_row_of_another_part_is_noticed_not_fatal(self):
        source = self.csv("LED,GP1,RP2040,U1\nVCC,,CONN,J1\n")
        result = self.generate(source)
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N102"])
        self.assertEqual(self.pins(), {"LED": ["GP1"]})

    def test_unconnected_pin_rows_are_information(self):
        source = self.csv("LED,GP1,RP2040,U1\n,GP2,RP2040,U1\n,3,CONN,J1\n")
        result = self.generate(source, "--strict")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        codes = [d["code"] for d in
                 load_json(self.out / OUTPUT_FILES["json"])["diagnostics"]]
        self.assertEqual(sorted(codes), ["I101", "I101", "I203"])

    def test_every_row_is_either_mapped_or_diagnosed(self):
        """A file of 6 data rows yields 6 accounted outcomes."""
        source = self.csv(
            "A,GP1,RP2040,U1\n"          # mapped
            "B,GP2,RP2040,U1,EXTRA\n"    # E102
            "C,,RP2040,U1\n"             # E103
            ",GP4,RP2040,U1\n"           # I101
            "E,,CONN,J1\n"               # N102
            "F,GP6,RP2040,U1\n"          # mapped
        )
        collector = DiagnosticCollector()
        connections = bom_csv.read_connections(source, "U1", collector)
        self.assertEqual([(c.net, c.pin, c.line) for c in connections],
                         [("A", "GP1", 2), ("F", "GP6", 7)])
        self.assertEqual(
            sorted((d.code, d.line) for d in collector.sorted()),
            [("E102", 3), ("E103", 4), ("I101", 5), ("N102", 6)],
        )


class TestCsvHeaderAndDialect(TempDirTestCase):
    """PMG-002 (pad column) and PMG-047 (dialects that state themselves)."""

    def pins(self) -> dict:
        return load_json(self.out / OUTPUT_FILES["json"])["pins"]

    def test_pad_column_is_never_used_as_the_pin(self):
        source = self.csv(
            "U1,2,GPIO0,LED\nU1,3,GPIO1,BTN\n",
            header="RefDes,Pin Number,Pin Name,Net",
        )
        result = self.generate(source, "--strict")
        self.assertEqual(result.code, 0, result.stderr)
        doc = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(doc["pins"], {"BTN": ["GP1"], "LED": ["GP0"]})
        self.assertEqual(
            {(c["raw_pin"], c["pad"], c["pin"]) for c in doc["connections"]},
            {("GPIO0", "2", "GP0"), ("GPIO1", "3", "GP1")},
        )

    def test_column_order_does_not_matter(self):
        orders = (
            ("Net,Pin,Component,RefDes", "LED,GP1,RP2040,U1"),
            ("RefDes,Net,Pin", "U1,LED,GP1"),
            ("Pad,Pin,RefDes,Net,Component", "3,GP1,U1,LED,RP2040"),
            ("pin name,designator,net name", "GP1,U1,LED"),
        )
        for i, (header, row) in enumerate(orders):
            with self.subTest(header=header):
                out = self.tmp / f"o{i}"
                source = self.csv(row + "\n", header=header, name=f"n{i}.csv")
                result = self.generate(source, out=out)
                self.assertEqual(result.code, 0, result.stderr)
                self.assertEqual(
                    load_json(out / OUTPUT_FILES["json"])["pins"],
                    {"LED": ["GP1"]},
                )

    def test_pad_only_input_is_fatal(self):
        source = self.csv("U1,2,LED\n", header="RefDes,Pin Number,Net")
        result = self.generate(source)
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F005"])
        self.assertIn("pad", result.stderr.lower())
        self.assertEqual(tree_digest(self.out), {})

    def test_two_columns_for_the_same_field_are_fatal(self):
        source = self.csv(
            "U1,GP1,GP2,LED\n", header="RefDes,Pin,Pin Name,Net",
        )
        result = self.generate(source)
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F004"])

    def test_missing_required_column_is_fatal(self):
        source = self.csv("LED,GP1\n", header="Net,Pin")
        result = self.generate(source)
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F003"])
        self.assertIn("RefDes", result.stderr)

    def test_semicolon_tab_and_sep_preamble(self):
        cases = {
            "semi.csv": "Net;Pin;RefDes\nLED;GP1;U1\n",
            "tab.csv": "Net\tPin\tRefDes\nLED\tGP1\tU1\n",
            "sep.csv": "sep=;\nNet;Pin;RefDes\nLED;GP1;U1\n",
            "bom.csv": "﻿Net,Pin,RefDes\nLED,GP1,U1\n",
            "crlf.csv": "Net,Pin,RefDes\r\nLED,GP1,U1\r\n\r\n",
        }
        for name, text in cases.items():
            with self.subTest(name=name):
                out = self.tmp / name.replace(".", "_")
                result = self.generate(self.write(name, text), out=out)
                self.assertEqual(result.code, 0, result.stderr)
                self.assertEqual(
                    load_json(out / OUTPUT_FILES["json"])["pins"],
                    {"LED": ["GP1"]},
                )
                if name == "sep.csv":
                    # N302: no Component column, so the part's identity
                    # could not be checked (corrective pass).
                    self.assertEqual(result.codes(), ["N101", "N302"])

    def test_sep_preamble_line_numbers_are_file_line_numbers(self):
        source = self.write(
            "sep.csv", "sep=,\nNet,Pin,RefDes\nLED,GP1,U1\nBAD,GP99,U1\n",
        )
        result = self.generate(source)
        self.assertEqual(result.code, 3)
        self.assertIn("ERROR [E201] line 4:", result.stderr)

    def test_utf16_with_bom_is_read_and_announced(self):
        source = self.write(
            "u16.csv", "Net,Pin,RefDes\nLED,GP1,U1\n", encoding="utf-16",
        )
        result = self.generate(source)
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N101", "N302"])
        self.assertEqual(self.pins(), {"LED": ["GP1"]})

    def test_undeclared_encodings_are_refused_never_guessed(self):
        cases = {
            "latin1.csv": "Net,Pin,RefDes\nLED\xb5,GP1,U1\n".encode("latin-1"),
            "utf16le_no_bom.csv": "Net,Pin,RefDes\nLED,GP1,U1\n".encode(
                "utf-16-le"
            ),
        }
        for name, data in cases.items():
            with self.subTest(name=name):
                path = self.tmp / name
                path.write_bytes(data)
                result = self.generate(path, out=self.tmp / ("o_" + name))
                self.assertEqual(result.code, 1)
                self.assertEqual(result.codes(), ["F002"])
                self.assertIn("UTF-8", result.stderr)

    def test_header_only_file_is_fatal(self):
        result = self.generate(self.csv(""))
        self.assertEqual(result.code, 1)
        self.assertIn(result.codes()[0], ("F003", "F010"))


class TestNumericPins(TempDirTestCase):
    """PMG-002 / OD-03 option A: a bare number is not a GPIO by default."""

    BODY = "LED,2,RP2040,U1\nBTN,3,RP2040,U1\n"

    def test_bare_numbers_fail_by_default_strict_or_not(self):
        for extra in ((), ("--strict",)):
            with self.subTest(extra=extra):
                result = self.generate(self.csv(self.BODY), *extra)
                self.assertEqual(result.code, 3)
                self.assertEqual(result.codes(), ["E202", "E202", "E302"])
                self.assertIn("--allow-numeric-pins", result.stderr)
                self.assertEqual(tree_digest(self.out), {})

    def test_opt_in_maps_them_and_records_a_notice_each(self):
        result = self.generate(self.csv(self.BODY), "--allow-numeric-pins")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N201", "N201"])
        doc = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(doc["pins"], {"BTN": ["GP3"], "LED": ["GP2"]})
        self.assertIs(doc["generation"]["options"]["allow_numeric_pins"], True)
        self.assertEqual(
            {c["resolution"] for c in doc["connections"]}, {"numeric"}
        )

    def test_opt_in_does_not_apply_where_numbers_mean_nothing(self):
        result = self.generate(
            self.csv("LED,2,STM32,U1\n"), "--allow-numeric-pins",
            mcu="stm32g0",
        )
        self.assertEqual(result.code, 3)
        self.assertIn("E203", result.codes())

    def test_opt_in_never_invents_a_pin_that_does_not_exist(self):
        result = self.generate(
            self.csv("LED,99,RP2040,U1\nOK,GP1,RP2040,U1\n"),
            "--allow-numeric-pins",
        )
        self.assertEqual(result.code, 3)
        self.assertEqual(tree_digest(self.out), {})

    def test_mixed_names_and_numbers_fail_on_the_numbers_only(self):
        result = self.generate(self.csv("LED,GP2,RP2040,U1\nBTN,3,RP2040,U1\n"))
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["E202"])


class TestNoGuessingNormalization(unittest.TestCase):
    """PMG-003: board labels are not turned into port pins."""

    def test_catch_all_pattern_is_gone_from_every_profile(self):
        for name in PROFILES_WITHOUT_CATCH_ALL:
            text = (REPO_ROOT / "tools" / "pinmapgen" / "profiles"
                    / f"{name}.toml").read_text(encoding="utf-8")
            active = [ln for ln in text.splitlines()
                      if not ln.lstrip().startswith("#")]
            self.assertFalse(
                any("([A-Z])(\\\\d+)" in ln and "P{0}{1}" in ln
                    for ln in active),
                name,
            )

    def test_arduino_style_labels_do_not_resolve_by_pattern(self):
        for name in PROFILES_WITHOUT_CATCH_ALL:
            profile = registry.get_profile(name)
            for label in ("D2", "D13", "B7", "C3"):
                with self.subTest(profile=name, label=label):
                    resolution = profile.resolve_pin(label)
                    self.assertNotEqual(resolution.method, "pattern")
                    if resolution.kind == "gpio":
                        # Only a documented alias may still resolve.
                        self.assertEqual(resolution.method, "alias")

    def test_stm32_arduino_names_are_unknown(self):
        profile = registry.get_profile("stm32g0")
        for label in ("A0", "A5", "D2"):
            self.assertEqual(profile.resolve_pin(label).kind, "unknown")

    def test_samd21_a6_is_not_pa06(self):
        profile = registry.get_profile("atsamd21")
        self.assertEqual(profile.resolve_pin("A6").kind, "unknown")
        # Corrective pass: A5 is an Arduino Zero label and is refused too,
        # with the Zero pin named; the port name is what resolves.
        a5 = profile.resolve_pin("A5")
        self.assertEqual((a5.kind, a5.pin), ("rejected", None))
        self.assertIn("Arduino Zero A5 is PB02", a5.detail)
        pb02 = profile.resolve_pin("PB02")
        self.assertEqual((pb02.kind, pb02.pin), ("gpio", "PB02"))

    def test_canonical_and_vendor_names_still_resolve(self):
        cases = {
            "stm32g0": {"PA5": "PA5", "GPIOB6": "PB6", "pa0": "PA0"},
            "atsamd21": {"PA02": "PA02", "PA2": "PA02"},
            "atmega328p": {"PB5": "PB5"},
            "rp2040": {"GP4": "GP4", "GPIO4": "GP4", "IO5": "GP5"},
            "esp32": {"GPIO21": "GPIO21", "IO4": "GPIO4"},
            "nrf52840": {"P0.13": "P0_13", "P1.2": "P1_02"},
        }
        for name, pairs in cases.items():
            profile = registry.get_profile(name)
            for raw, expected in pairs.items():
                with self.subTest(profile=name, raw=raw):
                    resolution = profile.resolve_pin(raw)
                    self.assertEqual(
                        (resolution.kind, resolution.pin), ("gpio", expected)
                    )


class TestNonGpioPins(TempDirTestCase):
    """PMG-009: a complete symbol export must be able to pass --strict."""

    def test_full_rp2040_symbol_passes_strict_and_accounts_for_every_pin(self):
        result = self.generate(FIXTURES / "rp2040_full_symbol.csv", "--strict")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N202", "N202"])
        doc = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(
            doc["metadata"]["accounting"],
            {"connections": 25, "gpio": 7, "non_gpio": 18, "duplicate": 0,
             "ignored": 0, "rejected": 0},
        )
        self.assertEqual(
            doc["pins"],
            {"I2C0_SCL": ["GP5"], "I2C0_SDA": ["GP4"], "ISENSE": ["GP27"],
             "LED": ["GP25"], "UART_RX": ["GP1"], "UART_TX": ["GP0"],
             "VBAT_SENSE": ["GP26"]},
        )
        categories = {
            c["raw_pin"]: c["category"]
            for c in doc["connections"] if c["kind"] == "non_gpio"
        }
        self.assertEqual(categories["IOVDD"], "supply")
        self.assertEqual(categories["GND"], "ground")
        self.assertEqual(categories["XIN"], "oscillator")
        self.assertEqual(categories["SWCLK"], "debug")
        self.assertEqual(categories["USB_DP"], "usb")
        self.assertEqual(categories["QSPI_SS"], "flash")
        self.assertEqual(categories["RUN"], "reset")
        info = [d for d in doc["diagnostics"] if d["code"] == "I201"]
        self.assertEqual(len(info), 1)
        self.assertIn("18 connection(s)", info[0]["message"])

    def test_non_gpio_pins_never_reach_the_pin_map_or_firmware(self):
        self.generate(FIXTURES / "rp2040_full_symbol.csv")
        header = (self.out / OUTPUT_FILES["arduino"]).read_text("utf-8")
        for rail in ("_3V3", "GND", "XIN", "SWCLK", "QSPI_SS", "USB_D_P"):
            self.assertNotIn(f"#define {rail} ", header)

    def test_every_profile_recognises_its_supply_and_ground(self):
        expectations = {
            "rp2040": ("IOVDD", "GND"), "rp2350": ("IOVDD", "GND"),
            "esp32": ("3V3", "GND"), "esp32s3": ("3V3", "GND"),
            "esp32c3": ("3V3", "GND"), "stm32g0": ("VDD", "VSS"),
            "stm32f411": ("VDD", "VSS"), "stm32h743": ("VDD", "VSS"),
            "nrf52840": ("VDD", "VSS"), "atmega328p": ("VCC", "GND"),
            "atmega2560": ("VCC", "GND"), "atsamd21": ("VDDIO", "GND"),
            "atsamd51": ("VDDIO", "GND"),
        }
        self.assertEqual(set(expectations), set(registry.list_profiles()))
        for name, pins in expectations.items():
            profile = registry.get_profile(name)
            for pin in pins:
                with self.subTest(profile=name, pin=pin):
                    resolution = profile.resolve_pin(pin)
                    self.assertEqual(resolution.kind, "non_gpio")
                    self.assertIn(
                        resolution.category,
                        ("supply", "ground", "board_power"),
                    )

    def test_a_gpio_capable_pin_is_never_classified_non_gpio(self):
        for name in registry.list_profiles():
            profile = registry.get_profile(name)
            for pin in profile.pins:
                with self.subTest(profile=name, pin=pin):
                    self.assertEqual(profile.resolve_pin(pin).kind, "gpio")

    def test_unknown_pin_is_still_an_error(self):
        result = self.generate(
            self.csv("LED,GP1,RP2040,U1\nWHAT,MYSTERY_PIN,RP2040,U1\n")
        )
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["E201"])
        self.assertIn("--ignore-pin", result.stderr)

    def test_ignore_pin_is_explicit_recorded_and_exact(self):
        source = self.csv(
            "LED,GP1,RP2040,U1\nWHAT,MYSTERY_PIN,RP2040,U1\n"
            "ALSO,OTHER_PIN,RP2040,U1\n"
        )
        partial = self.generate(source, "--ignore-pin", "MYSTERY_PIN",
                                out=self.tmp / "partial")
        self.assertEqual(partial.code, 3)          # OTHER_PIN still unknown
        self.assertEqual(partial.codes(), ["E201", "N203"])

        result = self.generate(
            source, "--ignore-pin", "mystery_pin", "--ignore-pin",
            "OTHER_PIN", "--strict",
        )
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N203", "N203"])
        doc = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(doc["pins"], {"LED": ["GP1"]})
        self.assertEqual(doc["metadata"]["accounting"]["ignored"], 2)
        self.assertEqual(
            doc["generation"]["options"]["ignore_pins"],
            ["MYSTERY_PIN", "OTHER_PIN"],
        )

    def test_ignore_pin_cannot_hide_a_real_gpio(self):
        # Corrective pass: 0.6.0 as first written left the GPIO out with
        # only a notice (exit 0). A GPIO of the MCU cannot be ignored.
        result = self.generate(
            self.csv("LED,GP1,RP2040,U1\nBTN,GP2,RP2040,U1\n"),
            "--ignore-pin", "GP2",
        )
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["E206"])
        self.assertIn("GP2", result.stderr)
        self.assertEqual(tree_digest(self.out), {})


class TestDecoratedPinNames(unittest.TestCase):
    """Symbol pin names that list alternate functions."""

    def test_one_gpio_token_resolves_with_a_notice_method(self):
        cases = (
            ("rp2040", "GPIO26/ADC0", "GP26"),
            ("rp2040", "GPIO26_ADC0", "GP26"),
            ("stm32g0", "PA13/SWDIO", "PA13"),
            ("stm32g0", "PC14-OSC32_IN", "PC14"),
            ("nrf52840", "AIN0/P0.02", "P0_02"),
            ("esp32", "RXD0/IO3", "GPIO3"),
        )
        for name, raw, expected in cases:
            with self.subTest(profile=name, raw=raw):
                resolution = registry.get_profile(name).resolve_pin(raw)
                self.assertEqual(
                    (resolution.kind, resolution.pin, resolution.method),
                    ("gpio", expected, "decorated"),
                )

    def test_two_different_gpio_tokens_are_ambiguous(self):
        resolution = registry.get_profile("rp2040").resolve_pin("GP1_GP2")
        self.assertEqual(resolution.kind, "ambiguous")

    def test_overbar_and_gate_suffix_notation(self):
        profile = registry.get_profile("rp2040")
        self.assertEqual(profile.resolve_pin("~{QSPI_SS}").kind, "non_gpio")
        self.assertEqual(profile.resolve_pin("IOVDD@3").kind, "non_gpio")
        self.assertEqual(profile.resolve_pin("!RUN").kind, "non_gpio")


class TestRp2350Containment(TempDirTestCase):
    """PMG-004: no package is chosen silently; ADC names are not guessed."""

    def test_adc_channel_names_are_rejected_with_the_reason(self):
        result = self.generate(
            self.csv("VSENSE,ADC0,RP2350,U1\nLED,GP2,RP2350,U1\n"),
            mcu="rp2350",
        )
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["E205"])
        self.assertIn("package-specific", result.stderr)
        self.assertIn("RP2350A", result.stderr)
        self.assertIn("RP2350B", result.stderr)

    def test_naming_the_gpio_works_on_either_package(self):
        profile = registry.get_profile("rp2350")
        self.assertEqual(profile.resolve_pin("GPIO26/ADC0").pin, "GP26")
        self.assertEqual(profile.resolve_pin("GPIO40/ADC0").pin, "GP40")
        self.assertEqual(profile.resolve_pin("GP26").pin, "GP26")

    def test_profile_states_that_it_covers_both_packages(self):
        info = registry.get_profile_info("rp2350")
        self.assertIn("RP2350A", info["description"])
        self.assertIn("RP2350B", info["description"])
        self.assertIn("no package-specific checks", info["description"])


class TestEagleXml(TempDirTestCase):
    """PMG-039 / PMG-040."""

    def test_entity_declarations_are_refused_quickly(self):
        started = time.monotonic()
        result = self.generate(FIXTURES / "eagle_entity_expansion.sch")
        elapsed = time.monotonic() - started
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F006"])
        self.assertIn("entity", result.stderr)
        self.assertLess(elapsed, 5.0)
        self.assertEqual(tree_digest(self.out), {})

    def test_exponential_entity_bomb_is_refused_without_expansion(self):
        entities = "".join(
            f"<!ENTITY e{i} '{('&e' + str(i - 1) + ';') * 10}'>"
            for i in range(1, 12)
        )
        text = (
            '<?xml version="1.0"?>\n<!DOCTYPE eagle [<!ENTITY e0 "AAAAAAAAAA">'
            f"{entities}]>\n<eagle><drawing><schematic><sheets><sheet><nets>"
            '<net name="&e11;"><segment><pinref part="U1" pin="GPIO2"/>'
            "</segment></net></nets></sheet></sheets></schematic></drawing>"
            "</eagle>\n"
        )
        started = time.monotonic()
        result = self.generate(self.write("bomb.sch", text))
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F006"])
        self.assertLess(time.monotonic() - started, 5.0)

    def test_external_entity_is_never_read(self):
        secret = self.write("secret.txt", "TOP-SECRET-CONTENT")
        text = (
            '<?xml version="1.0"?>\n<!DOCTYPE eagle [<!ENTITY x SYSTEM '
            f"'{secret.as_uri()}'>]>\n<eagle><drawing><schematic><sheets>"
            '<sheet><nets><net name="&x;"><segment><pinref part="U1" '
            'pin="GPIO2"/></segment></net></nets></sheet></sheets>'
            "</schematic></drawing></eagle>\n"
        )
        result = self.generate(self.write("xxe.sch", text))
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F006"])
        self.assertNotIn("TOP-SECRET-CONTENT", result.stdout + result.stderr)

    def test_genuine_doctype_is_accepted(self):
        result = self.generate(
            REPO_ROOT / "hardware" / "exports" / "sample_schematic.sch",
            "--strict",
        )
        self.assertEqual(result.code, 0, result.stderr)
        doc = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(doc["source"]["format"], "eagle-sch")
        self.assertTrue(doc["pins"])

    def test_mcu_inside_a_module_is_fatal_and_says_why(self):
        result = self.generate(FIXTURES / "eagle_mcu_inside_module.sch")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F007"])
        self.assertIn("module(s) CPU", result.stderr)
        self.assertIn("not supported", result.stderr)
        self.assertEqual(tree_digest(self.out), {})

    def test_top_level_mcu_in_a_modular_design_is_noticed(self):
        result = self.generate(
            FIXTURES / "eagle_module_with_top_level_mcu.sch", "--strict",
        )
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), ["N601"])
        self.assertEqual(
            load_json(self.out / OUTPUT_FILES["json"])["pins"],
            {"BTN": ["GP3"], "LED": ["GP2"]},
        )

    def test_malformed_and_foreign_xml_are_fatal(self):
        cases = {
            "truncated.sch": "<?xml version='1.0'?><eagle><drawing>",
            "foreign.sch": "<?xml version='1.0'?><kicad_sch/>",
            "empty.sch": "",
            "binary.sch": "\x10\x00\x1a\x00binary eagle v5",
        }
        for name, text in cases.items():
            with self.subTest(name=name):
                result = self.generate(
                    self.write(name, text), out=self.tmp / ("o_" + name),
                )
                self.assertEqual(result.code, 1)
                self.assertEqual(result.codes(), ["F003"])

    def test_connections_carry_source_lines(self):
        collector = DiagnosticCollector()
        connections = eagle_sch.read_connections(
            FIXTURES / "eagle_module_with_top_level_mcu.sch", "U1", collector,
        )
        self.assertEqual(
            sorted((c.net, c.pin, c.line) for c in connections),
            [("BTN", "GPIO3", 9), ("LED", "GPIO2", 8)],
        )

    def test_unknown_reference_lists_parts(self):
        collector = DiagnosticCollector()
        with self.assertRaises(PinmapGenError) as ctx:
            eagle_sch.read_connections(
                FIXTURES / "eagle_module_with_top_level_mcu.sch", "U99",
                collector,
            )
        self.assertEqual(ctx.exception.diagnostic.code, "F010")
        self.assertIn("U1", ctx.exception.diagnostic.message)

    @staticmethod
    def _sch(nets: str) -> str:
        return (
            "<?xml version='1.0' encoding='utf-8'?>\n"
            "<eagle version='9.6.2'><drawing><schematic>\n"
            "<parts><part name='U1' library='x' deviceset='RP2040'/>"
            "<part name='R1' library='x' deviceset='R'/></parts>\n"
            "<sheets><sheet><nets>\n" + nets +
            "</nets></sheet></sheets></schematic></drawing></eagle>\n"
        )

    GOOD_NET = (
        "<net name='LED'><segment><pinref part='U1' gate='G$1' pin='GPIO5'/>"
        "</segment></net>\n"
    )

    def test_mcu_pin_on_a_net_without_a_name_is_an_error(self):
        # Found in the 0.6.0 self-review: this connection used to vanish.
        for name_attr in ("name=''", "name='  '", ""):
            with self.subTest(net=name_attr):
                text = self._sch(
                    self.GOOD_NET +
                    f"<net {name_attr}><segment>"
                    "<pinref part='U1' gate='G$1' pin='GPIO11'/>"
                    "</segment></net>\n"
                )
                out = self.tmp / f"o{len(name_attr)}"
                result = self.generate(self.write("n.sch", text), out=out)
                self.assertEqual(result.code, 3)
                self.assertEqual(result.codes(), ["E106"])
                self.assertIn("GPIO11", result.stderr)
                self.assertIn("net name", result.stderr)
                self.assertIn("line 6", result.stderr)
                self.assertFalse(out.exists() and any(out.rglob("*.json")))

    def test_mcu_pin_reference_without_a_pin_is_an_error(self):
        for pin_attr in ("", "pin=''", "pin=' '"):
            with self.subTest(pin=pin_attr):
                text = self._sch(
                    self.GOOD_NET +
                    "<net name='BTN'><segment>"
                    f"<pinref part='U1' gate='G$1' {pin_attr}/>"
                    "</segment></net>\n"
                )
                result = self.generate(
                    self.write("p.sch", text), out=self.tmp / f"p{len(pin_attr)}",
                )
                self.assertEqual(result.code, 3)
                self.assertEqual(result.codes(), ["E106"])
                self.assertIn("'BTN'", result.stderr)
                self.assertIn("pin name", result.stderr)

    def test_pin_reference_without_a_part_is_an_error(self):
        # It cannot be shown to belong to another part, so it may be the
        # MCU's - the same rule as a CSV row with an empty RefDes.
        text = self._sch(
            self.GOOD_NET +
            "<net name='BTN'><segment><pinref gate='G$1' pin='GPIO6'/>"
            "</segment></net>\n"
        )
        result = self.generate(self.write("q.sch", text))
        self.assertEqual(result.code, 3)
        self.assertEqual(result.codes(), ["E106"])
        self.assertIn("part name", result.stderr)

    def test_incomplete_reference_of_another_part_is_not_our_concern(self):
        text = self._sch(
            self.GOOD_NET +
            "<net name=''><segment><pinref part='R1' gate='G$1' pin='1'/>"
            "</segment></net>\n"
            "<net name='X'><segment><pinref part='R1' gate='G$1'/>"
            "</segment></net>\n"
        )
        result = self.generate(self.write("r.sch", text), "--strict")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), [])
        data = json.loads(
            (self.out / "pinmaps" / "pinmap.json").read_text(encoding="utf-8")
        )
        self.assertEqual(data["pins"], {"LED": ["GP5"]})

    def test_legacy_api_reports_instead_of_dropping_silently(self):
        text = self._sch(
            self.GOOD_NET +
            "<net name='BTN'><segment><pinref part='U1' gate='G$1'/>"
            "</segment></net>\n"
        )
        path = self.write("legacy.sch", text)
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            nets = eagle_sch.get_mcu_nets_from_schematic(path, "U1")
        self.assertEqual(nets, {"LED": ["GPIO5"]})
        self.assertIn("ERROR [E106]", stderr.getvalue())


class TestProfilePinNameContainment(TempDirTestCase):
    """PMG-028 (containment): hostile pin names cannot reach generated code."""

    EVIL = """
[profile]
schema_version = 1
name = "evil"

[normalization]
canonical_prefix = "X"

[[pins.groups]]
names = ['X1"); import os; os.system("echo INJECTED"); ("']
capabilities = ["gpio"]
"""

    def test_profile_with_code_in_a_pin_name_is_rejected(self):
        profile_dir = self.tmp / "profiles"
        self.write("profiles/evil.toml", self.EVIL)
        check = run_cli("profiles", "check", "evil", "--profile-dir",
                        profile_dir)
        self.assertEqual(check.code, 1)
        self.assertIn("FAILED", check.stderr)

        result = run_cli(
            "--csv", self.csv("LED,X1,EVIL,U1\n"), "--mcu", "evil",
            "--mcu-ref", "U1", "--out-root", self.out,
            "--profile-dir", profile_dir,
        )
        self.assertEqual(result.code, 1)
        self.assertEqual(result.codes(), ["F009"])
        self.assertEqual(tree_digest(self.out), {})


if __name__ == "__main__":
    unittest.main()
