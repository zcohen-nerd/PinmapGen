"""0.6.0 regression tests: validity of the generated artifacts.

- ``pinmap.json`` conforms to the published contract
  (``docs/pinmap.schema.json``) and carries consistent provenance.
- Generated firmware files are syntactically sound, agree with the JSON pin
  map and with each other, and never contain a made-up pin value.
- Text from the schematic or the command line cannot escape the comment it
  is shown in (PMG-028 containment).
- An MCU/format combination that cannot be represented fails before
  anything is written (PMG-006).
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

from tests.v060_support import (
    FIXTURES,
    MANIFEST,
    OUTPUT_FILES,
    REPO_ROOT,
    TempDirTestCase,
    load_json,
    run_cli,
    tree_digest,
)
from tools import pinmapgen
from tools.pinmapgen.naming import comment_text
from tools.pinmapgen.provenance import (
    INVALID_NOTICE,
    JSON_SCHEMA_VERSION,
    banner_lines,
)

SCHEMA_PATH = REPO_ROOT / "docs" / "pinmap.schema.json"


# ---------------------------------------------------------------------------
# A small JSON Schema validator (standard library only).
#
# It implements exactly the keywords docs/pinmap.schema.json uses, and
# refuses a schema that uses any other keyword, so the schema cannot grow a
# rule these tests silently ignore. When the ``jsonschema`` package is
# installed (CI installs it) the same documents are validated with it too.
# ---------------------------------------------------------------------------

_ANNOTATIONS = {"$schema", "$id", "title", "description", "$defs"}
_TYPES = {
    "object": dict, "array": list, "string": str, "boolean": bool,
    "null": type(None),
}


class SchemaError(AssertionError):
    pass


def _type_ok(value, name: str) -> bool:
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[name])


def schema_errors(value, schema: dict, root: dict, path: str = "$") -> list[str]:
    errors: list[str] = []
    for keyword, rule in schema.items():
        if keyword in _ANNOTATIONS or keyword in ("then",):
            continue
        if keyword == "$ref":
            target = root
            for part in rule.removeprefix("#/").split("/"):
                target = target[part]
            errors += schema_errors(value, target, root, path)
        elif keyword == "type":
            names = rule if isinstance(rule, list) else [rule]
            if not any(_type_ok(value, n) for n in names):
                errors.append(f"{path}: expected {rule}, got {type(value).__name__}")
        elif keyword == "enum":
            if value not in rule:
                errors.append(f"{path}: {value!r} is not one of {rule}")
        elif keyword == "const":
            if value != rule:
                errors.append(f"{path}: {value!r} != {rule!r}")
        elif keyword == "pattern":
            if isinstance(value, str) and not re.search(rule, value):
                errors.append(f"{path}: {value!r} does not match {rule}")
        elif keyword == "minLength":
            if isinstance(value, str) and len(value) < rule:
                errors.append(f"{path}: shorter than {rule}")
        elif keyword == "minimum":
            if _type_ok(value, "number") and value < rule:
                errors.append(f"{path}: {value} < {rule}")
        elif keyword == "minItems":
            if isinstance(value, list) and len(value) < rule:
                errors.append(f"{path}: fewer than {rule} items")
        elif keyword == "uniqueItems":
            if rule and isinstance(value, list):
                seen = [json.dumps(v, sort_keys=True) for v in value]
                if len(seen) != len(set(seen)):
                    errors.append(f"{path}: items are not unique")
        elif keyword == "items":
            if isinstance(value, list):
                for i, item in enumerate(value):
                    errors += schema_errors(item, rule, root, f"{path}[{i}]")
        elif keyword == "required":
            if isinstance(value, dict):
                errors += [
                    f"{path}: missing {name!r}" for name in rule
                    if name not in value
                ]
        elif keyword == "properties":
            if isinstance(value, dict):
                for name, sub in rule.items():
                    if name in value:
                        errors += schema_errors(
                            value[name], sub, root, f"{path}.{name}")
        elif keyword == "additionalProperties":
            if isinstance(value, dict):
                known = set(schema.get("properties", {}))
                for name, item in value.items():
                    if name in known:
                        continue
                    if rule is False:
                        errors.append(f"{path}: unexpected property {name!r}")
                    elif isinstance(rule, dict):
                        errors += schema_errors(
                            item, rule, root, f"{path}.{name}")
        elif keyword == "oneOf":
            matches = sum(
                1 for sub in rule if not schema_errors(value, sub, root, path)
            )
            if matches != 1:
                errors.append(f"{path}: matches {matches} of oneOf, need 1")
        elif keyword == "allOf":
            for sub in rule:
                errors += schema_errors(value, sub, root, path)
        elif keyword == "if":
            if not schema_errors(value, rule, root, path):
                errors += schema_errors(
                    value, schema.get("then", {}), root, path)
        else:
            raise SchemaError(f"schema keyword not supported by the test "
                              f"validator: {keyword!r}")
    return errors


def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def assert_valid(test: unittest.TestCase, document: dict, label: str) -> None:
    schema = load_schema()
    errors = schema_errors(document, schema, schema)
    test.assertEqual(errors, [], f"{label} violates docs/pinmap.schema.json")
    try:
        import jsonschema
    except ImportError:
        return
    validator = jsonschema.Draft202012Validator(schema)
    found = [f"{'/'.join(map(str, e.path))}: {e.message}"
             for e in validator.iter_errors(document)]
    test.assertEqual(found, [], f"{label} (jsonschema)")


RICH = (
    "LED-1,GP1,RP2040,U1\nLED_1,GP2,RP2040,U1\nSPI,GP5,RP2040,U1\n"
    "EN,GP7,RP2040,U1\nEN,GP6,RP2040,U1\nI2C0_SDA,GP20,RP2040,U1\n"
    "I2C0_SCL,GP21,RP2040,U1\nCAN_P,GP10,RP2040,U1\nCAN_N,GP11,RP2040,U1\n"
    "ADC_IN,GP26,RP2040,U1\nSPI0_MOSI,GP19,RP2040,U1\n"
    "SPI0_MISO,GP16,RP2040,U1\nSPI0_SCK,GP18,RP2040,U1\n"
    "UART0_TX,GP12,RP2040,U1\nPWM_FAN,GP14,RP2040,U1\n"
    "3V3,IOVDD,RP2040,U1\nGND,GND,RP2040,U1\nUSB_D+,USB_DP,RP2040,U1\n"
    "LED-1,A,LED,D1\n"
)


class TestSchemaFile(unittest.TestCase):
    def test_schema_is_a_draft_2020_12_schema(self):
        schema = load_schema()
        self.assertEqual(
            schema["$schema"], "https://json-schema.org/draft/2020-12/schema",
        )
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema is not installed (CI installs it)")
        jsonschema.Draft202012Validator.check_schema(schema)

    def test_schema_version_matches_the_generator(self):
        schema = load_schema()
        pattern = schema["properties"]["schema_version"]["pattern"]
        self.assertRegex(JSON_SCHEMA_VERSION, pattern)
        self.assertEqual(JSON_SCHEMA_VERSION.split(".")[0], "1")

    def test_test_validator_rejects_what_it_should(self):
        # The validator above is only evidence if it can fail.
        schema = load_schema()
        good = {
            "net": "A", "raw_pin": "GP1", "kind": "gpio", "pin": "GP1",
            "resolution": "exact",
        }
        conn = schema["$defs"]["connection"]
        self.assertEqual(schema_errors(good, conn, schema), [])
        for bad in (
            {**good, "kind": "mapped"},                       # enum
            {k: v for k, v in good.items() if k != "pin"},    # if/then
            {**good, "extra": 1},                             # additional
            {**good, "net": 5},                               # type
            {"net": "A", "raw_pin": "X", "kind": "rejected"},  # if/then
            {k: v for k, v in good.items() if k != "net"},    # required
        ):
            self.assertTrue(schema_errors(bad, conn, schema), bad)
        self.assertTrue(schema_errors("xyz", schema["$defs"]["sha256"], schema))
        self.assertTrue(schema_errors(-1, schema["$defs"]["count"], schema))
        self.assertTrue(schema_errors(True, schema["$defs"]["count"], schema))
        self.assertTrue(schema_errors({}, schema, schema))


class TestPinmapJsonContract(TempDirTestCase):
    def _json(self, source: Path, *extra: str, mcu: str = "rp2040",
              ref: str = "U1", code: int = 0, sub: str = "") -> dict:
        result = self.generate(source, *extra, mcu=mcu, ref=ref)
        self.assertEqual(result.code, code, result.stderr)
        return load_json(self.out / sub / OUTPUT_FILES["json"])

    def test_typical_design(self):
        data = self._json(self.csv(RICH), "--mermaid")
        assert_valid(self, data, "rich design")
        self.assertEqual(data["schema_version"], JSON_SCHEMA_VERSION)

    def test_generator_writes_no_field_the_schema_does_not_describe(self):
        data = self._json(self.csv(RICH))
        schema = load_schema()
        self.assertEqual(sorted(data), sorted(schema["properties"]))
        for section in ("generation", "source", "profile", "generated",
                        "metadata"):
            with self.subTest(section=section):
                described = set(schema["properties"][section]["properties"])
                self.assertEqual(set(data[section]) - described, set())
        self.assertEqual(
            set(data["generation"]["options"]),
            set(schema["properties"]["generation"]["properties"]["options"]
                ["properties"]),
        )

    def test_design_with_warnings_notices_and_options(self):
        source = self.csv(
            "LED,7,RP2040,U1\nBOOT,GP5/SDA,RP2040,U1\nTP,TP1,RP2040,U1\n"
            "3V3,GP3,RP2040,U1\n"
        )
        data = self._json(source, "--allow-numeric-pins", "--ignore-pin",
                          "TP1")
        assert_valid(self, data, "warnings/notices")
        self.assertEqual(data["generation"]["status"], "ok-with-warnings")
        self.assertEqual(data["generation"]["options"]["ignore_pins"], ["TP1"])
        self.assertTrue(data["generation"]["options"]["allow_numeric_pins"])

    def test_invalid_artifact_also_conforms_and_says_so(self):
        source = self.csv("LED,GP1,RP2040,U1\nBAD,ZZ9,RP2040,U1\nN,7,RP2040,U1\n")
        data = self._json(source, "--allow-errors", code=3,
                          sub="pinmapgen-invalid")
        assert_valid(self, data, "invalid artifact")
        self.assertIs(data["generation"]["valid"], False)
        self.assertEqual(data["generation"]["status"], "invalid")
        self.assertEqual(data["metadata"]["accounting"]["rejected"], 2)

    def test_eagle_schematic_input(self):
        data = self._json(
            REPO_ROOT / "hardware" / "exports" / "sample_schematic.sch",
        )
        assert_valid(self, data, "EAGLE input")
        self.assertEqual(data["source"]["format"], "eagle-sch")

    def test_every_builtin_profile(self):
        samples = {
            "rp2040": "LED,GP25,M,U1\nVSENSE,ADC0,M,U1\n",
            "rp2350": "LED,GP25,M,U1\nX,GP40,M,U1\n",
            "esp32": "LED,GPIO2,M,U1\nBTN,IO4,M,U1\n",
            "esp32c3": "LED,GPIO2,M,U1\n",
            "esp32s3": "LED,GPIO2,M,U1\n",
            "stm32g0": "LED,PA5,M,U1\nBTN,PC13,M,U1\n",
            "stm32f411": "LED,PC13,M,U1\n",
            "stm32h743": "LED,PB0,M,U1\n",
            "nrf52840": "LED,P0.13,M,U1\nBTN,P1.02,M,U1\n",
            "atsamd21": "LED,PA17,M,U1\n",
            "atsamd51": "LED,PA17,M,U1\n",
            "atmega328p": "LED,PB5,M,U1\nBTN,PD2,M,U1\n",
            "atmega2560": "LED,PB7,M,U1\n",
        }
        from tools.pinmapgen.profile_registry import registry

        builtin = {
            name for name in registry.list_profiles()
            if registry.get_profile_info(name).get("source") != "custom"
        }
        self.assertLessEqual(set(samples), builtin)
        # No Arduino header: atsamd51 has no board pin table (E401) and
        # nrf52840 has no Arduino numbering at all (E402).
        skip_arduino = {"atsamd51", "nrf52840"}
        for mcu, body in samples.items():
            with self.subTest(mcu=mcu):
                out = self.tmp / mcu
                extra = ["--no-arduino"] if mcu in skip_arduino else []
                result = self.generate(
                    self.csv(body, name=f"{mcu}.csv"), *extra, mcu=mcu,
                    out=out,
                )
                self.assertEqual(result.code, 0, result.stderr)
                data = load_json(out / OUTPUT_FILES["json"])
                assert_valid(self, data, mcu)
                self.assertEqual(data["mcu"], mcu)
                self.assertEqual(data["profile"]["origin"], "builtin")

    def test_committed_examples_conform(self):
        examples = sorted(
            (REPO_ROOT / "examples").glob("*/generated/pinmaps/pinmap.json")
        )
        self.assertGreaterEqual(len(examples), 3)
        for path in examples:
            with self.subTest(example=path.parts[-4]):
                data = load_json(path)
                assert_valid(self, data, path.parts[-4])
                self.assertEqual(
                    data["generated"]["version"], pinmapgen.__version__,
                    "examples must be regenerated for this release",
                )


class TestProvenance(TempDirTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.source = self.csv(RICH, name="board rev-B.csv")
        result = self.generate(self.source, "--mermaid")
        self.assertEqual(result.code, 0, result.stderr)
        self.data = load_json(self.out / OUTPUT_FILES["json"])

    def test_source_digest_is_the_digest_of_the_file(self):
        self.assertEqual(
            self.data["source"]["sha256"],
            hashlib.sha256(self.source.read_bytes()).hexdigest(),
        )
        self.assertEqual(self.data["source"]["name"], "board rev-B.csv")
        self.assertEqual(self.data["source"]["format"], "csv")

    def test_profile_digest_identifies_the_profile_content(self):
        toml = (REPO_ROOT / "tools" / "pinmapgen" / "profiles" / "rp2040.toml")
        expected = hashlib.sha256(
            toml.read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest()
        self.assertEqual(self.data["profile"]["sha256"], expected)
        self.assertEqual(self.data["profile"]["name"], "rp2040")

    def test_generator_version_is_recorded(self):
        self.assertEqual(self.data["generated"]["version"], pinmapgen.__version__)
        self.assertEqual(self.data["generated"]["generator"], "PinmapGen")

    def test_every_artifact_names_its_generation_source_and_profile(self):
        generation = self.data["generation"]["id"]
        needles = [
            f"PinmapGen {pinmapgen.__version__}",
            generation,
            "board rev-B.csv",
            self.data["source"]["sha256"][:16],
            "rp2040",
            self.data["profile"]["sha256"][:16],
            "U1",
        ]
        for fmt in ("micropython", "arduino", "markdown", "mermaid"):
            text = (self.out / OUTPUT_FILES[fmt]).read_text(encoding="utf-8")
            head = "\n".join(text.splitlines()[:25])
            for needle in needles:
                with self.subTest(fmt=fmt, needle=needle):
                    self.assertIn(needle, head)

    def test_no_artifact_contains_a_local_path(self):
        needles = {
            str(self.tmp), self.tmp.as_posix(),
            str(self.tmp).replace("\\", "\\\\"), str(REPO_ROOT),
            REPO_ROOT.as_posix(), str(Path.home()), Path.home().as_posix(),
        }
        for rel in [*OUTPUT_FILES.values(), MANIFEST]:
            text = (self.out / rel).read_text(encoding="utf-8")
            for needle in needles:
                with self.subTest(file=rel):
                    self.assertNotIn(needle, text)

    def test_options_that_change_the_result_are_recorded(self):
        out = self.tmp / "opts"
        source = self.csv("LED,4,RP2040,U1\nX,TP1,RP2040,U1\n", name="o.csv")
        result = self.generate(
            source, "--allow-numeric-pins", "--ignore-pin", "tp1",
            "--no-arduino", out=out,
        )
        self.assertEqual(result.code, 0, result.stderr)
        options = load_json(out / OUTPUT_FILES["json"])["generation"]["options"]
        self.assertEqual(options, {
            "allow_errors": False,
            "allow_numeric_pins": True,
            "formats": ["json", "micropython", "markdown"],
            "ignore_pins": ["TP1"],
        })


def fake_machine() -> types.ModuleType:
    """Stand-in for MicroPython's ``machine`` so the module can be executed."""
    module = types.ModuleType("machine")

    class _Device:
        IN, OUT, PULL_UP, PULL_DOWN = 0, 1, 2, 3

        def __init__(self, *args, **kwargs):
            self.args, self.kwargs = args, kwargs

        def __getattr__(self, name):
            return lambda *a, **k: None

    for name in ("Pin", "ADC", "PWM", "I2C", "SPI", "UART"):
        setattr(module, name, type(name, (_Device,), {}))
    return module


def run_module(path: Path) -> dict:
    source = path.read_text(encoding="utf-8")
    namespace: dict = {"__name__": "pinmap_micropython"}
    with mock.patch.dict(sys.modules, {"machine": fake_machine()}):
        exec(compile(source, str(path.name), "exec"), namespace)
    return namespace


def header_defines(text: str) -> dict[str, str]:
    """``#define NAME value`` pairs of object-like macros in a header."""
    return dict(re.findall(r"(?m)^#define ([A-Za-z_]\w*) ([^\s(][^\s]*)", text))


class TestFirmwareAgreesWithThePinMap(TempDirTestCase):
    def setUp(self) -> None:
        super().setUp()
        result = self.generate(self.csv(RICH), "--mermaid")
        self.assertEqual(result.code, 0, result.stderr)
        self.data = load_json(self.out / OUTPUT_FILES["json"])
        self.header = (self.out / OUTPUT_FILES["arduino"]).read_text(
            encoding="utf-8")
        self.module_path = self.out / OUTPUT_FILES["micropython"]

    def _expected(self) -> dict[str, int]:
        """identifier -> GPIO number, derived from pinmap.json alone."""
        expected: dict[str, int] = {}
        for net, pins in self.data["pins"].items():
            names = self.data["identifiers"][net]
            names = names if isinstance(names, list) else [names]
            self.assertEqual(len(names), len(pins), net)
            for name, pin in zip(names, pins, strict=True):
                self.assertNotIn(name, expected)
                expected[name] = int(pin.removeprefix("GP"))
        return expected

    def test_every_pin_has_exactly_one_constant_in_the_header(self):
        expected = self._expected()
        self.assertEqual(len(expected), 15)
        defines = header_defines(self.header)
        for name, number in expected.items():
            with self.subTest(name=name):
                self.assertEqual(defines.get(name), str(number))
                self.assertEqual(
                    len(re.findall(rf"(?m)^#define {name}\b", self.header)), 1,
                )

    def test_every_pin_has_exactly_one_constant_in_the_module(self):
        expected = self._expected()
        namespace = run_module(self.module_path)
        for name, number in expected.items():
            with self.subTest(name=name):
                self.assertEqual(namespace.get(name), number)
        text = self.module_path.read_text(encoding="utf-8")
        for name in expected:
            self.assertEqual(len(re.findall(rf"(?m)^{name} = ", text)), 1, name)

    def test_no_constant_exists_for_something_that_is_not_in_the_pin_map(self):
        expected = set(self._expected())
        namespace = run_module(self.module_path)
        int_constants = {
            name for name, value in namespace.items()
            if isinstance(value, int) and not isinstance(value, bool)
            and name.isupper()
        }
        self.assertEqual(int_constants - expected, set())
        # Supply and USB pins are accounted for in the JSON, never emitted.
        for forbidden in ("IOVDD", "GND", "USB_DP"):
            self.assertNotRegex(self.header, rf"(?m)^#define \w*{forbidden}\b")

    def test_header_is_structurally_sound(self):
        lines = self.header.splitlines()
        self.assertRegex(lines[0], r"^#ifndef PINMAP_ARDUINO_\w+_H$")
        self.assertEqual(lines[1], lines[0].replace("#ifndef", "#define"))
        self.assertRegex(lines[-1], r"^#endif\b")
        self.assertEqual(
            len(re.findall(r"(?m)^#if", self.header)),
            len(re.findall(r"(?m)^#endif", self.header)),
        )
        self.assertEqual(self.header.count("/*"), self.header.count("*/"))
        self.assertEqual(self.header.count("{"), self.header.count("}"))
        self.assertEqual(self.header.count("("), self.header.count(")"))
        self.assertNotIn("#error", self.header)
        # A macro continuation must be followed by another line.
        self.assertFalse(lines[-1].endswith("\\"))
        self.assertTrue(self.header.endswith("\n"))
        self.assertTrue(self.header.isascii() or "�" not in self.header)

    def test_helper_functions_use_the_mapped_pins(self):
        namespace = run_module(self.module_path)
        helpers = [n for n, v in namespace.items()
                   if callable(v) and n.startswith("setup_")]
        self.assertTrue(helpers, "expected bus helper functions")
        for name in helpers:
            with self.subTest(helper=name):
                namespace[name]()  # must not raise NameError on a constant

    def test_documentation_lists_every_net_and_pin(self):
        markdown = (self.out / OUTPUT_FILES["markdown"]).read_text(
            encoding="utf-8")
        mermaid = (self.out / OUTPUT_FILES["mermaid"]).read_text(
            encoding="utf-8")
        for net, pins in self.data["pins"].items():
            for pin in pins:
                with self.subTest(net=net, pin=pin):
                    self.assertIn(pin, markdown)
                    self.assertIn(pin, mermaid)
            self.assertIn(net, markdown)
        # The constants of a multi-pin net are listed next to its pins.
        for name in self.data["identifiers"]["EN"]:
            self.assertIn(name, markdown)


class TestNoInventedPinValues(TempDirTestCase):
    """PMG-006: an unrepresentable pin fails; it never becomes ``255``."""

    def test_mcu_without_a_board_pin_table_fails_the_arduino_output(self):
        source = self.csv("LED,PA17,M,U1\nBTN,PB3,M,U1\n")
        result = self.generate(source, mcu="atsamd51")
        self.assertEqual(result.code, 3)
        # N302: the Component text "M" names no device (corrective pass).
        self.assertEqual(result.codes(), ["E401", "E401", "N302"])
        self.assertIn("--no-arduino", result.stderr)
        self.assertEqual(tree_digest(self.out), {})

    def test_same_design_without_the_arduino_output_is_fine(self):
        source = self.csv("LED,PA17,M,U1\nBTN,PB3,M,U1\n")
        result = self.generate(source, "--no-arduino", "--strict",
                               mcu="atsamd51")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertFalse((self.out / OUTPUT_FILES["arduino"]).exists())
        namespace = run_module(self.out / OUTPUT_FILES["micropython"])
        self.assertEqual(namespace["LED"], "PA17")

    def test_pin_absent_from_the_board_table_fails(self):
        # ATmega328P: PB6/PB7 are the crystal pins, not Arduino pins.
        source = self.csv("LED,PB5,M,U1\nXT,PB6,M,U1\n")
        result = self.generate(source, "--no-micropython", mcu="atmega328p")
        self.assertEqual(result.code, 3)
        self.assertIn("E401", result.codes())
        self.assertIn("PB6", result.stderr)
        self.assertEqual(tree_digest(self.out), {})

    def test_allow_errors_header_cannot_compile_and_has_no_sentinel(self):
        source = self.csv("LED,PA17,M,U1\n")
        result = self.generate(source, "--allow-errors", mcu="atsamd51")
        self.assertEqual(result.code, 3)
        header = (self.out / "pinmapgen-invalid" / OUTPUT_FILES["arduino"]
                  ).read_text(encoding="utf-8")
        self.assertIn("#error", header)
        self.assertLess(header.index("#error"), header.index("#include"))
        self.assertNotRegex(header, r"(?m)^#define LED\b")
        self.assertNotRegex(header, r"\b255\b")

    def test_no_generated_header_uses_255_as_a_pin(self):
        cases = {
            "rp2040": "A,GP0,M,U1\nB,GP29,M,U1\n",
            "esp32": "A,GPIO4,M,U1\nB,GPIO33,M,U1\n",
            "atmega328p": "A,PB5,M,U1\nB,PC5,M,U1\nC,PD7,M,U1\n",
            "atmega2560": "A,PB7,M,U1\nB,PE0,M,U1\n",
            "atsamd21": "A,PA17,M,U1\nB,PA02,M,U1\n",
            "stm32g0": "A,PA5,M,U1\n",
        }
        # nrf52840 is not in this list any more: no Arduino header is
        # generated for it at all (see TestNrfArduinoIsRefused in
        # test_v060_corrective.py).
        for mcu, body in cases.items():
            with self.subTest(mcu=mcu):
                out = self.tmp / mcu
                result = self.generate(
                    self.csv(body, name=f"{mcu}.csv"), mcu=mcu, out=out,
                )
                self.assertEqual(result.code, 0, result.stderr)
                header = (out / OUTPUT_FILES["arduino"]).read_text(
                    encoding="utf-8")
                data = load_json(out / OUTPUT_FILES["json"])
                defines = header_defines(header)
                for net in data["pins"]:
                    self.assertIn(net, defines)
                    self.assertNotEqual(defines[net], "255")

    def test_known_arduino_numbers_for_the_uno(self):
        # Independent of the generator's tables: the Arduino Uno pinout.
        source = self.csv(
            "D0,PD0,M,U1\nD7,PD7,M,U1\nD8,PB0,M,U1\nD13,PB5,M,U1\n"
            "AN0,PC0,M,U1\nAN5,PC5,M,U1\n"
        )
        result = self.generate(source, "--no-micropython", mcu="atmega328p")
        self.assertEqual(result.code, 0, result.stderr)
        defines = header_defines(
            (self.out / OUTPUT_FILES["arduino"]).read_text(encoding="utf-8"))
        self.assertEqual(
            {k: defines[k] for k in ("D0", "D7", "D8", "D13", "AN0", "AN5")},
            {"D0": "0", "D7": "7", "D8": "8", "D13": "13", "AN0": "A0",
             "AN5": "A5"},
        )

    def test_format_that_cannot_run_on_the_mcu_is_flagged(self):
        avr = self.generate(self.csv("LED,PB5,M,U1\n"), mcu="atmega328p")
        self.assertEqual(avr.codes(), ["W402", "N302"])
        # Corrective pass: the nRF52840 Arduino header was a warning
        # (W401) with raw Nordic numbers in the file; it is now refused.
        out = self.tmp / "nrf"
        nrf = self.generate(self.csv("LED,P0.13,M,U1\n", name="n.csv"),
                            mcu="nrf52840", out=out)
        self.assertEqual(nrf.code, 3)
        self.assertEqual(nrf.codes(), ["E402", "N302"])
        self.assertEqual(tree_digest(out), {})
        strict = self.generate(self.csv("LED,P0.13,M,U1\n", name="n.csv"),
                               "--strict", mcu="nrf52840", out=self.tmp / "s")
        self.assertEqual(strict.code, 3)
        clean = self.generate(self.csv("LED,P0.13,M,U1\n", name="n.csv"),
                              "--strict", "--no-arduino", mcu="nrf52840",
                              out=self.tmp / "c")
        self.assertEqual(clean.code, 0, clean.stderr)


class TestInvalidArtifactsCannotBeUsedByAccident(TempDirTestCase):
    def setUp(self) -> None:
        super().setUp()
        source = self.csv("LED,GP1,RP2040,U1\nBAD,ZZ9,RP2040,U1\n")
        result = self.generate(source, "--allow-errors", "--mermaid")
        self.assertEqual(result.code, 3)
        self.root = self.out / "pinmapgen-invalid"

    def test_python_module_raises_on_import(self):
        with self.assertRaises(RuntimeError) as caught:
            run_module(self.root / OUTPUT_FILES["micropython"])
        self.assertIn("INVALID", str(caught.exception))

    def test_header_stops_the_compiler_before_anything_else(self):
        header = (self.root / OUTPUT_FILES["arduino"]).read_text(
            encoding="utf-8")
        first_code = next(
            line for line in header.split("*/", 1)[1].splitlines()
            if line.strip()
        )
        self.assertTrue(first_code.startswith("#error"), first_code)

    def test_every_artifact_is_labelled_invalid(self):
        for fmt, rel in OUTPUT_FILES.items():
            with self.subTest(fmt=fmt):
                text = (self.root / rel).read_text(encoding="utf-8")
                if fmt == "json":
                    self.assertIs(json.loads(text)["generation"]["valid"], False)
                else:
                    self.assertIn(INVALID_NOTICE.split(" - ")[0], text)
                    self.assertIn("Do not build firmware", text)

    def test_valid_tree_is_not_created_by_an_invalid_run(self):
        self.assertEqual(
            sorted(p.name for p in self.out.iterdir()), ["pinmapgen-invalid"],
        )


HOSTILE_REF = 'U1"""+__import__("os").environ.setdefault("PMG_PWNED","1")+"""*/'
HOSTILE_NETS = [
    "I2C0_SDA\\", "I2C0_SCL*/", 'SPI0_MOSI"""', "CAN_P'", "CAN_N'",
    "ADC_X\\", "PWM_Y`", "UART0_TX\\", "LED_<b>|x|", "?? /", "%%{init}%%",
    '"]; click A "javascript:alert(1)', "EN*/ #error gotcha",
]


class TestHostileTextStaysInsideComments(TempDirTestCase):
    """PMG-028 containment for every piece of free text an artifact shows."""

    def _write(self) -> Path:
        import csv

        path = self.tmp / "hostile.csv"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["Net", "Pin", "Component", "RefDes"])
            for i, net in enumerate(HOSTILE_NETS):
                writer.writerow([net, f"GP{i}", "RP2040", HOSTILE_REF])
            # the last net is on two pins: its raw name appears in a comment
            writer.writerow([HOSTILE_NETS[-1], "GP20", "RP2040", HOSTILE_REF])
        return path

    def test_generated_code_is_unaffected(self):
        import os

        os.environ.pop("PMG_PWNED", None)
        self.addCleanup(os.environ.pop, "PMG_PWNED", None)
        result = self.generate(self._write(), "--mermaid", ref=HOSTILE_REF)
        self.assertEqual(result.code, 0, result.stderr)
        data = load_json(self.out / OUTPUT_FILES["json"])
        assert_valid(self, data, "hostile names")
        # The JSON keeps every name exactly.
        self.assertEqual(sorted(data["pins"]), sorted(HOSTILE_NETS))
        self.assertEqual(data["mcu_ref"], HOSTILE_REF)

        namespace = run_module(self.out / OUTPUT_FILES["micropython"])
        self.assertNotIn("PMG_PWNED", os.environ)
        constants = {n for n, v in namespace.items()
                     if isinstance(v, int) and n.isupper()}
        self.assertEqual(len(constants), len(HOSTILE_NETS) + 1)

        header = (self.out / OUTPUT_FILES["arduino"]).read_text(
            encoding="utf-8")
        # ("#error" inside a // comment is inert; a directive is not.)
        self.assertNotRegex(header, r"(?m)^\s*#\s*error")
        directives = set(re.findall(r"(?m)^\s*#\s*(\w+)", header))
        self.assertLessEqual(
            directives, {"ifndef", "define", "include", "endif", "if",
                         "ifdef", "else", "elif"},
        )
        self.assertEqual(header.count("/*"), 1)
        self.assertEqual(header.count("*/"), 1)
        self.assertEqual(header.count('"'), 0)
        for line in header.splitlines():
            if line.startswith("#define") and "//" in line:
                self.assertFalse(line.rstrip().endswith("\\"), line)
        defines = header_defines(header)
        self.assertEqual(
            sorted(int(v) for k, v in defines.items() if v.isdigit()
                   and k in constants),
            sorted([*range(len(HOSTILE_NETS)), 20]),
        )

        mermaid = (self.out / OUTPUT_FILES["mermaid"]).read_text(
            encoding="utf-8")
        self.assertNotIn('javascript:alert(1)"', mermaid)
        self.assertNotRegex(mermaid, r"(?m)^\s*click ")
        markdown = (self.out / OUTPUT_FILES["markdown"]).read_text(
            encoding="utf-8")
        self.assertNotIn("<b>", markdown.replace("`LED_<b>\\|x\\|`", ""))

    def test_comment_text_removes_everything_that_can_end_a_comment(self):
        nasty = 'a"b\'c`d\\e*/f\ng\rh\x0bi\x0cj\x85k\u2028l\u2029m<n>'
        cleaned = comment_text(nasty)
        for ch in "\"'`\\*\n\r\x0b\x0c\x85\u2028\u2029<>":
            self.assertNotIn(ch, cleaned)
        self.assertEqual(len(cleaned), len(nasty))
        self.assertEqual(comment_text("USB_D+ (rev 2) µC #1"),
                         "USB_D+ (rev 2) µC #1")

    def test_banner_fields_are_sanitised(self):
        canonical = {
            "generation": {"id": "0" * 16, "valid": True},
            "source": {"name": 'x"""\nimport os\n""".csv', "sha256": "a" * 64},
            "profile": {"name": "rp2040", "origin": "builtin"},
            "mcu_ref": "U1\n*/",
        }
        for line in banner_lines(canonical):
            self.assertNotIn("\n", line)
            self.assertNotIn('"', line)
            self.assertNotIn("*/", line)

    def test_names_with_control_characters_are_rejected(self):
        # An XML character reference can put a line break inside a name.
        sch = self.write("ctl.sch", (
            '<?xml version="1.0" encoding="utf-8"?>\n<eagle version="9.6.2">'
            "<drawing><schematic><parts>"
            '<part name="U1" library="l" deviceset="RP2040" device=""/>'
            "</parts><sheets><sheet><nets>"
            '<net name="EN&#10;import os" class="0"><segment>'
            '<pinref part="U1" gate="G$1" pin="GP1"/>'
            '<pinref part="U1" gate="G$1" pin="GP2"/></segment></net>'
            '<net name="OK" class="0"><segment>'
            '<pinref part="U1" gate="G$1" pin="GP3"/></segment></net>'
            "</nets></sheet></sheets></schematic></drawing></eagle>\n"
        ))
        result = self.generate(sch)
        self.assertEqual(result.code, 3)
        self.assertEqual(set(result.codes()), {"E105"})
        self.assertEqual(tree_digest(self.out), {})

        allowed = self.generate(sch, "--allow-errors")
        self.assertEqual(allowed.code, 3)
        module = self.out / "pinmapgen-invalid" / OUTPUT_FILES["micropython"]
        text = module.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(?m)^import os")
        data = load_json(
            self.out / "pinmapgen-invalid" / OUTPUT_FILES["json"])
        assert_valid(self, data, "control character")
        self.assertEqual(data["pins"], {"OK": ["GP3"]})


class TestFixturesAreLabelled(unittest.TestCase):
    def test_fixture_readme_says_the_files_are_synthetic(self):
        text = (FIXTURES / "README.md").read_text(encoding="utf-8").lower()
        self.assertIn("synthetic", text)
        self.assertIn("not", text)


class TestProfilesCheckStillWorks(unittest.TestCase):
    def test_every_builtin_profile_validates(self):
        from tools.pinmapgen.profile_registry import registry

        for name in registry.list_profiles():
            info = registry.get_profile_info(name)
            if info.get("source") == "custom":
                continue
            with self.subTest(profile=name):
                result = run_cli("profiles", "check", name)
                self.assertEqual(result.code, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
