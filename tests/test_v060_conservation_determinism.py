"""0.6.0 regression tests: data conservation and deterministic output.

Conservation (PMG-001/003/008/009/035): every connection of the selected
MCU that the parser reads is accounted for exactly once - mapped, a
recognized non-GPIO pin, a duplicate, explicitly ignored, or rejected with
an error. Nothing disappears between the input file and ``pinmap.json``.

Determinism (PMG-007/020): the generated files are a function of what the
input *says*, not of row order, column order, dialect, hash seed, output
location or working directory.
"""

from __future__ import annotations

import json
import os
import random
import re
import unittest
from pathlib import Path

from tests.v060_support import (
    MANIFEST,
    OUTPUT_FILES,
    TempDirTestCase,
    load_json,
    run_cli_subprocess,
    tree_digest,
)
from tools.pinmapgen import bom_csv
from tools.pinmapgen.diagnostics import DiagnosticCollector, Severity
from tools.pinmapgen.profile_registry import registry

KINDS = ("gpio", "non_gpio", "duplicate", "ignored", "rejected")

NON_GPIO_NAMES = [
    "IOVDD", "DVDD", "USB_VDD", "ADC_AVDD", "VREG_VIN", "VREG_VOUT", "GND",
    "XIN", "XOUT", "RUN", "SWCLK", "SWDIO", "USB_DP", "USB_DM", "TESTEN",
    "QSPI_SS", "IOVDD_2", "GND_1",
]
# None of these is an RP2040 pin name. Before 0.6.0 several were "repaired"
# into a GPIO (PMG-003) or dropped without failing the run (PMG-008).
REJECTED_NAMES = [
    "GP30", "GP99", "PA5", "D13", "A0", "IO30", "X1", "FOO", "P0.13", "PB7",
    "GPIO_5X", "5V", "GP05", "PIN5", "P5",
]
# The spellings the RP2040 profile documents for GPIO n.
SPELLINGS = ["GP{}", "GPIO{}", "IO{}", "gp{}"]
IGNORED_NAMES = ["NC", "TP1", "SHIELD"]


def random_netlist(rng: random.Random):
    """Rows for U1 with a known outcome for every row."""
    rows: list[tuple[str, str, str, str]] = []
    expected = dict.fromkeys(KINDS, 0)
    pins: dict[str, list[int]] = {}
    nets = [f"SIG{i}" for i in range(10)]

    for number in rng.sample(range(30), rng.randint(1, 18)):
        net = rng.choice(nets)
        spelling = rng.choice(SPELLINGS).format(number)
        rows.append((net, spelling, "RP2040", "U1"))
        expected["gpio"] += 1
        pins.setdefault(net, []).append(number)
        for _ in range(rng.choice([0, 0, 0, 1, 2])):
            again = rng.choice(SPELLINGS).format(number)
            rows.append((net, again, "RP2040", "U1"))
            expected["duplicate"] += 1

    for name in rng.sample(NON_GPIO_NAMES, rng.randint(0, 8)):
        rows.append((rng.choice(["3V3", "GND", "XTAL", "USB"]), name,
                     "RP2040", "U1"))
        expected["non_gpio"] += 1
    for name in rng.sample(REJECTED_NAMES, rng.randint(0, 4)):
        rows.append((f"BAD_{len(rows)}", name, "RP2040", "U1"))
        expected["rejected"] += 1
    for name in rng.sample(IGNORED_NAMES, rng.randint(0, 3)):
        rows.append((f"IGN_{len(rows)}", name, "RP2040", "U1"))
        expected["ignored"] += 1
    # Other parts, including ones whose designator merely starts with "U1"
    # and one that uses the same pin names: none of these is U1.
    for _ in range(rng.randint(0, 8)):
        rows.append((
            rng.choice(nets + ["GND", "3V3"]),
            rng.choice(["1", "2", "GP5", "A", "K", "GND"]),
            rng.choice(["R", "LED", "RP2040"]),
            rng.choice(["R1", "C3", "U2", "U10", "U11", "D1"]),
        ))
    rng.shuffle(rows)
    expected_pins = {
        net: [f"GP{n}" for n in sorted(numbers)]
        for net, numbers in pins.items()
    }
    return rows, expected, expected_pins


def write_rows(path: Path, rows, *, header=("Net", "Pin", "Component", "RefDes"),
               delimiter=",", quote_all=False, newline="\n", bom=False,
               order=(0, 1, 2, 3)) -> Path:
    def cell(value: str) -> str:
        if quote_all or delimiter in value or '"' in value:
            return '"' + value.replace('"', '""') + '"'
        return value

    lines = [delimiter.join(cell(header[i]) for i in order)]
    lines.extend(
        delimiter.join(cell(row[i]) for i in order) for row in rows
    )
    data = (newline.join(lines) + newline).encode("utf-8")
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + data)
    return path


class TestEveryConnectionIsAccountedFor(TempDirTestCase):
    def test_random_netlists_balance_row_for_row(self):
        profile = registry.get_profile("rp2040")
        for seed in range(80):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                rows, expected, expected_pins = random_netlist(rng)
                source = write_rows(self.tmp / f"n{seed}.csv", rows)
                collector = DiagnosticCollector(mcu="rp2040", mcu_ref="U1")
                connections = bom_csv.read_connections(source, "U1", collector)
                mcu_rows = [r for r in rows if r[3] == "U1"]
                self.assertEqual(len(connections), len(mcu_rows))

                canonical = profile.create_canonical_pinmap(
                    connections=connections, collector=collector,
                    ignore_pins=tuple(IGNORED_NAMES),
                )
                accounting = canonical["metadata"]["accounting"]
                self.assertEqual(
                    accounting, {"connections": len(mcu_rows), **expected},
                )
                self.assertEqual(
                    sum(accounting[k] for k in KINDS), len(mcu_rows),
                )
                self.assertEqual(len(canonical["connections"]), len(mcu_rows))
                # The mapping is exactly what the rows say - no pin gained,
                # lost or moved to another net.
                self.assertEqual(
                    {n: list(p) for n, p in canonical["pins"].items()},
                    expected_pins,
                )
                # Each rejected connection is an ERROR naming that pin.
                rejected = sorted(
                    e["raw_pin"] for e in canonical["connections"]
                    if e["kind"] == "rejected"
                )
                reported = sorted(
                    d.raw_pin for d in collector.of(Severity.ERROR)
                    if d.raw_pin is not None and d.stage == "normalize"
                )
                self.assertEqual(reported, rejected)
                self.assertEqual(
                    collector.exit_code(strict=False),
                    3 if expected["rejected"] else 0,
                )

    def test_pinmap_json_ledger_matches_the_input_rows(self):
        rows = [
            ("LED", "GP1", "RP2040", "U1"),
            ("LED", "GPIO1", "RP2040", "U1"),   # same pin, other spelling
            ("BTN", "GP2", "RP2040", "U1"),
            ("3V3", "IOVDD", "RP2040", "U1"),
            ("GND", "GND", "RP2040", "U1"),
            ("N$7", "TP1", "RP2040", "U1"),
            ("LED", "A", "LED", "D1"),
        ]
        source = write_rows(self.tmp / "ledger.csv", rows)
        result = self.generate(source, "--ignore-pin", "TP1", "--strict")
        self.assertEqual(result.code, 0, result.stderr)
        data = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(
            data["metadata"]["accounting"],
            {"connections": 6, "gpio": 2, "non_gpio": 2, "duplicate": 1,
             "ignored": 1, "rejected": 0},
        )
        self.assertEqual(data["pins"], {"BTN": ["GP2"], "LED": ["GP1"]})
        by_kind: dict[str, list[tuple[str, str]]] = {}
        for entry in data["connections"]:
            by_kind.setdefault(entry["kind"], []).append(
                (entry["net"], entry["raw_pin"])
            )
        self.assertEqual(by_kind["non_gpio"], [("3V3", "IOVDD"), ("GND", "GND")])
        self.assertEqual(by_kind["ignored"], [("N$7", "TP1")])
        self.assertEqual(len(by_kind["duplicate"]), 1)

    def test_same_pin_spelled_twice_is_one_connection_not_a_conflict(self):
        # PMG-035: GP5 and GPIO5 on one net used to count as two pins.
        source = self.csv("LED,GP5,RP2040,U1\nLED,GPIO5,RP2040,U1\n")
        result = self.generate(source, "--strict")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(result.codes(), [])
        data = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(data["pins"], {"LED": ["GP5"]})
        self.assertEqual(data["identifiers"], {"LED": "LED"})
        self.assertEqual(
            sorted(d["code"] for d in data["diagnostics"]), ["I202", "I203"],
        )

    def test_designator_must_match_exactly(self):
        source = self.csv(
            "A,GP1,RP2040,U1\nB,GP2,RP2040,U10\nC,GP3,RP2040,U11\n"
            "D,GP4,RP2040,XU1\n"
        )
        result = self.generate(source)
        self.assertEqual(result.code, 0, result.stderr)
        data = load_json(self.out / OUTPUT_FILES["json"])
        self.assertEqual(data["pins"], {"A": ["GP1"]})
        self.assertEqual(data["metadata"]["accounting"]["connections"], 1)

    def test_one_rejected_connection_blocks_the_whole_pin_map(self):
        source = self.csv(
            "A,GP1,RP2040,U1\nB,GP2,RP2040,U1\nC,GP31,RP2040,U1\n"
        )
        result = self.generate(source)
        self.assertEqual(result.code, 3)
        self.assertEqual(tree_digest(self.out), {})
        self.assertIn("GP31", result.stderr)


class TestMultiPinNets(TempDirTestCase):
    """PMG-007: a net on several pins must never depend on row order."""

    def _constants(self, body: str) -> tuple[dict, str, str]:
        out = self.tmp / f"o{abs(hash(body))}"
        result = self.generate(self.csv(body, name="multi.csv"), out=out)
        self.assertEqual(result.code, 0, result.stderr)
        self.assertIn("W305", result.codes())
        return (
            load_json(out / OUTPUT_FILES["json"]),
            (out / OUTPUT_FILES["arduino"]).read_text(encoding="utf-8"),
            (out / OUTPUT_FILES["micropython"]).read_text(encoding="utf-8"),
        )

    def test_both_row_orders_give_the_same_constants(self):
        first = self._constants("EN,GP10,RP2040,U1\nEN,GP9,RP2040,U1\n")
        second = self._constants("EN,GP9,RP2040,U1\nEN,GP10,RP2040,U1\n")
        for data, header, module in (first, second):
            self.assertEqual(data["pins"], {"EN": ["GP9", "GP10"]})
            self.assertEqual(data["identifiers"], {"EN": ["EN_1", "EN_2"]})
            self.assertIn("#define EN_1 9 ", header)
            self.assertIn("#define EN_2 10 ", header)
            self.assertRegex(module, r"(?m)^EN_1 = 9\b")
            self.assertRegex(module, r"(?m)^EN_2 = 10\b")
            # No single constant silently standing for "the" pin of the net.
            self.assertNotRegex(header, r"(?m)^#define EN\s")
            self.assertNotRegex(module, r"(?m)^EN\s*=")

    def test_pins_are_in_natural_not_lexical_order(self):
        data, _, _ = self._constants(
            "BUS,GP10,RP2040,U1\nBUS,GP2,RP2040,U1\nBUS,GP1,RP2040,U1\n"
        )
        self.assertEqual(data["pins"], {"BUS": ["GP1", "GP2", "GP10"]})

    def test_indexed_names_cannot_collide_with_a_real_net(self):
        body = (
            "EN,GP2,RP2040,U1\nEN,GP3,RP2040,U1\nEN_1,GP4,RP2040,U1\n"
            "EN_2,GP5,RP2040,U1\n"
        )
        data, header, module = self._constants(body)
        flat: list[str] = []
        for value in data["identifiers"].values():
            flat.extend(value if isinstance(value, list) else [value])
        self.assertEqual(len(flat), 4)
        self.assertEqual(len(set(flat)), 4, f"identifier collision: {flat}")
        defined = re.findall(r"(?m)^#define (\w+) (\d+)\b", header)
        values = {name: int(num) for name, num in defined if name in flat}
        self.assertEqual(sorted(values.values()), [2, 3, 4, 5])
        self.assertEqual(len(values), 4)
        compile(module, "pinmap_micropython.py", "exec")


RICH_ROWS = [
    ("LED-1", "GP1", "RP2040", "U1"),
    ("LED_1", "GP2", "RP2040", "U1"),       # collides with LED-1 after cleanup
    ("Btn", "GP3", "RP2040", "U1"),
    ("BTN", "GP4", "RP2040", "U1"),         # collides with Btn by case
    ("SPI", "GP5", "RP2040", "U1"),         # reserved word
    ("EN", "GP7", "RP2040", "U1"),
    ("EN", "GP6", "RP2040", "U1"),          # multi-pin net
    ("EN_1", "GP8", "RP2040", "U1"),        # collides with the indexed name
    ("I2C0_SDA", "GP20", "RP2040", "U1"),
    ("I2C0_SCL", "GP21", "RP2040", "U1"),
    ("CAN_P", "GP10", "RP2040", "U1"),
    ("CAN_N", "GP11", "RP2040", "U1"),
    ("I2C0_SDA", "GPIO20", "RP2040", "U1"),  # duplicate by alias
    ("ADC_IN", "GP26", "RP2040", "U1"),
    ("3V3", "IOVDD", "RP2040", "U1"),
    ("GND", "GND", "RP2040", "U1"),
    ("USB_D+", "USB_DP", "RP2040", "U1"),
    ("LED-1", "A", "LED", "D1"),
    ("GND", "2", "R", "R1"),
]


def comparable(out: Path) -> dict[str, str]:
    """Generated files with the parts that *must* follow the file bytes
    (source digest, generation id, source line numbers) neutralised."""
    data = load_json(out / OUTPUT_FILES["json"])
    generation = data["generation"]["id"]
    source_digest = data["source"]["sha256"]
    files = {}
    for fmt, rel in OUTPUT_FILES.items():
        path = out / rel
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        text = text.replace(generation, "<generation>")
        text = text.replace(source_digest, "<source>")
        text = text.replace(source_digest[:16], "<source16>")
        if fmt == "json":
            doc = json.loads(text)
            for diagnostic in doc["diagnostics"]:
                diagnostic.pop("line", None)
            doc["diagnostics"].sort(key=lambda d: json.dumps(d, sort_keys=True))
            text = json.dumps(doc, indent=1, sort_keys=True)
        files[rel] = text
    return files


class TestRowOrderDoesNotMatter(TempDirTestCase):
    SHUFFLES = 300

    def _run(self, rows, name: str) -> dict[str, str]:
        out = self.tmp / "out"
        source = write_rows(self.tmp / "board.csv", rows)
        result = self.generate(source, "--mermaid", "--reproducible", out=out)
        self.assertEqual(result.code, 0, f"{name}: {result.stderr}")
        return comparable(out)

    def test_300_seeded_shuffles_give_identical_artifacts(self):
        reference = self._run(sorted(RICH_ROWS), "sorted")
        self.assertEqual(sorted(reference), sorted(OUTPUT_FILES.values()))
        rng = random.Random(600)
        seen_orders = set()
        for index in range(self.SHUFFLES):
            rows = list(RICH_ROWS)
            rng.shuffle(rows)
            seen_orders.add(tuple(rows))
            got = self._run(rows, f"shuffle {index}")
            if got != reference:
                differing = [rel for rel in reference if got[rel] != reference[rel]]
                self.fail(
                    f"shuffle {index} changed {differing}; row order was "
                    f"{[r[:2] for r in rows]}"
                )
        self.assertGreater(len(seen_orders), self.SHUFFLES - 5)

    def test_reference_has_the_expected_mapping(self):
        # Guards the test above against "identical because empty".
        out = self.tmp / "out"
        source = write_rows(self.tmp / "board.csv", RICH_ROWS)
        result = self.generate(source, "--mermaid", "--reproducible", out=out)
        self.assertEqual(result.code, 0, result.stderr)
        data = load_json(out / OUTPUT_FILES["json"])
        self.assertEqual(data["metadata"]["accounting"], {
            "connections": 17, "gpio": 13, "non_gpio": 3, "duplicate": 1,
            "ignored": 0, "rejected": 0,
        })
        self.assertEqual(data["pins"]["EN"], ["GP6", "GP7"])
        flat: list[str] = []
        for value in data["identifiers"].values():
            flat.extend(value if isinstance(value, list) else [value])
        self.assertEqual(len(flat), 13)
        self.assertEqual(len(set(flat)), 13, f"identifier collision: {flat}")
        self.assertEqual(len({name.upper() for name in flat}), 13)


class TestDialectDoesNotChangeTheMeaning(TempDirTestCase):
    VARIANTS = {
        "baseline": {},
        "semicolon": {"delimiter": ";"},
        "tab": {"delimiter": "\t"},
        "quoted": {"quote_all": True},
        "crlf": {"newline": "\r\n"},
        "bom": {"bom": True},
        "columns reordered": {"order": (3, 1, 0, 2)},
        "other header names": {
            "header": ("Net Name", "Pin Name", "Value", "Reference"),
        },
    }

    def test_same_connectivity_same_digest_and_same_pin_map(self):
        results = {}
        for name, options in self.VARIANTS.items():
            out = self.tmp / name.replace(" ", "_")
            source = write_rows(self.tmp / "board.csv", RICH_ROWS, **options)
            result = self.generate(source, "--reproducible", out=out)
            self.assertEqual(result.code, 0, f"{name}: {result.stderr}")
            data = load_json(out / OUTPUT_FILES["json"])
            results[name] = (
                data["source"]["connectivity_sha256"], data["pins"],
                data["connections"], data["identifiers"],
                data["source"]["sha256"],
            )
        base = results["baseline"]
        for name, got in results.items():
            with self.subTest(variant=name):
                self.assertEqual(got[:4], base[:4])
        # The file digest, by contrast, follows the bytes.
        self.assertNotEqual(results["semicolon"][4], base[4])

    def test_digest_changes_when_the_connectivity_changes(self):
        def digest(rows, name):
            out = self.tmp / name
            source = write_rows(self.tmp / "board.csv", rows)
            result = self.generate(source, "--reproducible", out=out)
            self.assertEqual(result.code, 0, result.stderr)
            return load_json(out / OUTPUT_FILES["json"])["source"][
                "connectivity_sha256"]

        base = digest(RICH_ROWS, "base")
        moved = [("ADC_IN", "GP27", *r[2:]) if r[0] == "ADC_IN" else r
                 for r in RICH_ROWS]
        renamed = [("ADC_INPUT", *r[1:]) if r[0] == "ADC_IN" else r
                   for r in RICH_ROWS]
        dropped = [r for r in RICH_ROWS if r[0] != "ADC_IN"]
        power = [("3V3", "DVDD", *r[2:]) if r[1] == "IOVDD" else r
                 for r in RICH_ROWS]
        digests = {
            "base": base,
            "pin moved": digest(moved, "moved"),
            "net renamed": digest(renamed, "renamed"),
            "connection removed": digest(dropped, "dropped"),
            "supply pin changed": digest(power, "power"),
        }
        self.assertEqual(len(set(digests.values())), len(digests), digests)
        # Rows of other components are not part of this MCU's connectivity.
        other = [*RICH_ROWS, ("GND", "1", "C", "C9")]
        self.assertEqual(digest(other, "other"), base)


class TestIdenticalInputGivesIdenticalBytes(TempDirTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.source = write_rows(self.tmp / "board.csv", RICH_ROWS)

    def _generate(self, out: Path) -> dict[str, str]:
        result = self.generate(self.source, "--mermaid", "--reproducible",
                               out=out)
        self.assertEqual(result.code, 0, result.stderr)
        return tree_digest(out)

    def test_two_runs_are_byte_identical_including_the_manifest(self):
        first = self._generate(self.tmp / "one")
        second = self._generate(self.tmp / "nested" / "deeper" / "two")
        self.assertEqual(sorted(first), sorted([*OUTPUT_FILES.values(), MANIFEST]))
        self.assertEqual(first, second)

    def test_rerun_into_the_same_directory_changes_nothing(self):
        out = self.tmp / "same"
        first = self._generate(out)
        self.assertEqual(self._generate(out), first)

    def test_location_of_the_input_file_is_not_recorded(self):
        elsewhere = self.tmp / "some" / "other place" / "board.csv"
        elsewhere.parent.mkdir(parents=True)
        elsewhere.write_bytes(self.source.read_bytes())
        first = self._generate(self.tmp / "one")
        result = self.generate(elsewhere, "--mermaid", "--reproducible",
                               out=self.tmp / "two")
        self.assertEqual(result.code, 0, result.stderr)
        self.assertEqual(tree_digest(self.tmp / "two"), first)
        for rel in first:
            text = (self.tmp / "two" / rel).read_text(encoding="utf-8")
            for needle in (str(self.tmp), self.tmp.as_posix(),
                           str(self.tmp).replace("\\", "\\\\"),
                           "other place"):
                self.assertNotIn(needle, text, rel)

    def test_hash_seeds_0_to_7_and_random(self):
        digests = {}
        for seed in [*map(str, range(8)), "random"]:
            out = self.tmp / f"seed-{seed}"
            proc = run_cli_subprocess(
                "--csv", self.source, "--mcu", "rp2040", "--mcu-ref", "U1",
                "--out-root", out, "--mermaid", "--reproducible",
                env={"PYTHONHASHSEED": seed},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr.decode())
            digests[seed] = tree_digest(out)
        reference = digests["0"]
        self.assertEqual(len(reference), 6)
        for seed, digest in digests.items():
            with self.subTest(seed=seed):
                self.assertEqual(digest, reference)
        # The in-process run of this test process agrees as well.
        self.assertEqual(self._generate(self.tmp / "inproc"), reference)

    def test_colliding_identifiers_are_the_same_under_every_hash_seed(self):
        """Suffixes for colliding names are decided by sorted order only.

        'SPI' and 'MOSI' are reserved and want SPI_PIN / MOSI_PIN, which
        two other nets already sanitize to: three nets compete for each
        clean name and its _2 / _3 suffixes. Which net gets which must not
        depend on set or dict iteration order.
        """
        rows = [
            ("SPI", "GP2"), ("SPI_PIN", "GP3"), ("SPI-PIN", "GP4"),
            ("MOSI", "GP5"), ("MOSI_PIN", "GP6"), ("MOSI.PIN", "GP7"),
            ("LED 1", "GP8"), ("LED-1", "GP9"), ("LED_1", "GP10"),
        ]
        source = write_rows(
            self.tmp / "collide.csv",
            [(net, pin, "RP2040", "U1") for net, pin in rows],
        )
        expected = {
            "SPI": "SPI_PIN_2", "SPI_PIN": "SPI_PIN", "SPI-PIN": "SPI_PIN_3",
            "MOSI": "MOSI_PIN_2", "MOSI_PIN": "MOSI_PIN",
            "MOSI.PIN": "MOSI_PIN_3",
            "LED_1": "LED_1", "LED 1": "LED_1_2", "LED-1": "LED_1_3",
        }
        digests = {}
        for seed in [*map(str, range(8)), "random"]:
            out = self.tmp / f"collide-{seed}"
            proc = run_cli_subprocess(
                "--csv", source, "--mcu", "rp2040", "--mcu-ref", "U1",
                "--out-root", out, "--reproducible",
                env={"PYTHONHASHSEED": seed},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr.decode())
            with self.subTest(seed=seed):
                data = load_json(out / OUTPUT_FILES["json"])
                self.assertEqual(data["identifiers"], expected)
            digests[seed] = tree_digest(out)
        for seed, digest in digests.items():
            with self.subTest(seed=seed):
                self.assertEqual(digest, digests["0"])

    def test_working_directory_does_not_matter(self):
        first = self._generate(self.tmp / "one")
        previous = os.getcwd()
        os.chdir(self.tmp)
        try:
            second = self._generate(self.tmp / "two")
        finally:
            os.chdir(previous)
        self.assertEqual(second, first)

    def test_timestamp_is_the_only_thing_reproducible_mode_pins(self):
        # Without --reproducible the files carry the real time; the pin
        # data is still identical.
        plain = self.tmp / "plain"
        result = self.generate(self.source, "--mermaid", out=plain)
        self.assertEqual(result.code, 0, result.stderr)
        pinned = self.tmp / "pinned"
        self._generate(pinned)
        a = load_json(plain / OUTPUT_FILES["json"])
        b = load_json(pinned / OUTPUT_FILES["json"])
        for key in ("pins", "connections", "identifiers", "source", "profile"):
            self.assertEqual(a[key], b[key], key)
        self.assertNotEqual(a["generated"]["timestamp"],
                            b["generated"]["timestamp"])
        self.assertNotEqual(a["generation"]["id"], b["generation"]["id"])


if __name__ == "__main__":
    unittest.main()
