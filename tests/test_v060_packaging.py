"""0.6.0 regression tests: packaging, release hygiene and documentation truth.

PMG-029 (release workflow), PMG-030 (documentation contradicting the
code), PMG-036 (sdist without the fixtures its tests need), PMG-043
(changelog / security policy) and PMG-046 (stale removal version).

Some checks read files that only exist in a repository checkout or an
unpacked sdist; none of them needs network access or git.
"""

from __future__ import annotations

import fnmatch
import re
import tomllib
import unittest

from tests.v060_support import REPO_ROOT, run_cli
from tools import pinmapgen
from tools.pinmapgen.diagnostics import CODES


def read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


class TestVersionConsistency(unittest.TestCase):
    def setUp(self) -> None:
        with (REPO_ROOT / "pyproject.toml").open("rb") as handle:
            self.declared = tomllib.load(handle)["project"]["version"]

    def test_declared_version_is_well_formed(self):
        self.assertRegex(self.declared, r"^\d+\.\d+\.\d+$")

    def test_fallback_version_matches_pyproject(self):
        self.assertEqual(pinmapgen._FALLBACK_VERSION, self.declared)

    def test_cli_reports_the_declared_version(self):
        result = run_cli("--version")
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stdout.split()[-1], pinmapgen.__version__)
        # An installed copy of an older build would make these differ; in a
        # checkout or sdist they are the same number.
        if pinmapgen.__version__ != self.declared:
            self.skipTest(
                f"a different pinmapgen ({pinmapgen.__version__}) is "
                "installed in this environment"
            )

    def test_changelog_has_a_section_for_this_version(self):
        changelog = read("CHANGELOG.md")
        self.assertRegex(
            changelog, rf"(?m)^## \[{re.escape(self.declared)}\]",
        )

    def test_migration_guide_exists_for_this_minor_version(self):
        major, minor, _ = self.declared.split(".")
        guide = REPO_ROOT / "docs" / "releases" / f"{major}.{minor}.0" / (
            "MIGRATION_GUIDE.md")
        if (major, minor) == ("0", "6"):
            self.assertTrue(guide.is_file(), guide)


class TestRepositoryPolicyFiles(unittest.TestCase):
    def test_security_policy_does_not_invent_a_contact_address(self):
        text = read("SECURITY.md")
        self.assertIn("Report a vulnerability", text)
        self.assertEqual(
            re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", text), [],
            "SECURITY.md must not list an e-mail address nobody designated",
        )
        self.assertNotRegex(text, r"https?://(?!github\.com)")

    def test_changelog_records_the_tag_that_has_no_release(self):
        changelog = read("CHANGELOG.md")
        section = changelog.split("## [0.5.1]", 1)[1].split("## [", 1)[0]
        self.assertIn("Tag only", section)
        self.assertIn("left in", section)

    def test_gitignore_covers_the_generator_working_files(self):
        ignore = read(".gitignore").splitlines()
        for entry in (".pinmapgen.lock", ".pinmapgen-txn/",
                      "pinmapgen-invalid/"):
            self.assertIn(entry, ignore)


def run_scripts(workflow_text: str) -> list[tuple[int, str]]:
    """``(line number, script text)`` of every ``run:`` step in a workflow.

    A deliberately small reader for the block styles GitHub workflows use
    (``run: |``, ``run: >`` and single-line ``run: cmd``); it does not need
    a YAML library.
    """
    lines = workflow_text.splitlines()
    scripts: list[tuple[int, str]] = []
    i = 0
    while i < len(lines):
        match = re.match(r"^(\s*)(?:- )?run:\s*(.*)$", lines[i])
        if not match:
            i += 1
            continue
        indent = len(match.group(1)) + (2 if "- run:" in lines[i] else 0)
        rest = match.group(2)
        start = i + 1
        if rest and rest[0] not in "|>":
            scripts.append((start, rest))
            i += 1
            continue
        body = []
        i += 1
        while i < len(lines) and (
            not lines[i].strip()
            or len(lines[i]) - len(lines[i].lstrip()) > indent
        ):
            body.append(lines[i])
            i += 1
        scripts.append((start, "\n".join(body)))
    return scripts


class TestReleaseWorkflow(unittest.TestCase):
    """PMG-029: nothing an outsider controls is pasted into a shell script."""

    def setUp(self) -> None:
        self.path = REPO_ROOT / ".github" / "workflows" / "release.yml"
        if not self.path.is_file():
            self.skipTest("workflow files are not part of this tree")
        self.text = self.path.read_text(encoding="utf-8")

    def test_reader_finds_the_scripts(self):
        scripts = run_scripts(self.text)
        self.assertGreaterEqual(len(scripts), 7)
        joined = "\n".join(body for _line, body in scripts)
        self.assertIn("gh release create", joined)
        self.assertIn("git log", joined)

    def test_reader_would_catch_an_interpolation(self):
        sample = (
            "    steps:\n"
            "    - name: bad\n"
            "      run: |\n"
            "        echo ${{ github.event.inputs.version }}\n"
            "    - run: echo ${{ github.ref }}\n"
            "    - name: ok\n"
            "      env:\n"
            "        V: ${{ github.ref }}\n"
            '      run: echo "$V"\n'
        )
        hits = [body for _l, body in run_scripts(sample) if "${{" in body]
        self.assertEqual(len(hits), 2)

    def test_no_expression_inside_any_run_script(self):
        offenders = [
            f"release.yml:{line}" for line, body in run_scripts(self.text)
            if "${{" in body
        ]
        self.assertEqual(offenders, [])

    def test_no_workflow_interpolates_event_text_into_a_script(self):
        # Across all workflows: event payload fields (titles, bodies,
        # inputs, branch names) are attacker-influenced text.
        risky = re.compile(
            r"\$\{\{\s*(github\.event\.|github\.head_ref|inputs\.)"
        )
        offenders = []
        for path in sorted(self.path.parent.glob("*.yml")):
            for line, body in run_scripts(path.read_text(encoding="utf-8")):
                if risky.search(body):
                    offenders.append(f"{path.name}:{line}")
        self.assertEqual(offenders, [])

    def test_version_is_validated_before_it_is_used(self):
        scripts = [body for _l, body in run_scripts(self.text)]
        first = next(body for body in scripts if "INPUT_VERSION" in body)
        self.assertIn("^v[0-9]+", first)
        self.assertLess(first.index("^v[0-9]+"), first.index("GITHUB_OUTPUT"))

    def test_commit_subjects_never_reach_a_step_output(self):
        for _line, body in run_scripts(self.text):
            if "git log" in body:
                self.assertNotIn("GITHUB_OUTPUT", body)
                self.assertNotIn("GITHUB_ENV", body)

    def test_release_does_not_overwrite_the_changelog(self):
        for _line, body in run_scripts(self.text):
            self.assertNotRegex(body, r">\s*CHANGELOG\.md")

    def test_only_the_release_job_can_write(self):
        self.assertEqual(self.text.count("contents: write"), 1)
        for path in self.path.parent.glob("*.yml"):
            if path.name == "release.yml":
                continue
            other = path.read_text(encoding="utf-8")
            self.assertNotIn("contents: write", other, path.name)


class TestSdistManifest(unittest.TestCase):
    """PMG-036: the sdist carries what its test suite reads."""

    def setUp(self) -> None:
        self.rules: list[tuple[str, list[str]]] = []
        self.singles: set[str] = set()
        for raw in read("MANIFEST.in").splitlines():
            parts = raw.split("#", 1)[0].split()
            if not parts:
                continue
            if parts[0] == "recursive-include":
                self.rules.append((parts[1].rstrip("/"), parts[2:]))
            elif parts[0] == "include":
                self.singles.update(parts[1:])

    def covered(self, rel: str) -> bool:
        if rel in self.singles:
            return True
        name = rel.rsplit("/", 1)[-1]
        return any(
            (rel == base or rel.startswith(base + "/"))
            and any(fnmatch.fnmatch(name, pattern) for pattern in patterns)
            for base, patterns in self.rules
        )

    def test_everything_the_tests_read_is_included(self):
        needed: list[str] = []
        for top in ("tests", "hardware/exports", "examples", "docs",
                    "fusion_addin", "tools/pinmapgen/profiles",
                    ".github/workflows"):
            root = REPO_ROOT / top
            if not root.is_dir():
                continue
            for path in root.rglob("*"):
                rel = path.relative_to(REPO_ROOT).as_posix()
                if (not path.is_file() or "__pycache__" in rel
                        or "/." in "/" + rel.split("/", 1)[1]
                        or "pinmapgen-invalid" in rel):
                    continue
                needed.append(rel)
        self.assertGreater(len(needed), 60)
        missing = sorted(rel for rel in needed if not self.covered(rel))
        self.assertEqual(missing, [], "add these to MANIFEST.in")

    def test_top_level_documents_are_included(self):
        for name in ("LICENSE", "README.md", "CHANGELOG.md", "SECURITY.md",
                     "pyproject.toml"):
            self.assertTrue(self.covered(name), name)

    def test_top_level_files_the_tests_read_are_included(self):
        """Every top-level file a test reads by name must ship too.

        The directory check above cannot see these, and a missing one
        (``.gitignore`` once) only shows when the suite runs from an
        unpacked sdist.
        """
        pattern = re.compile(r"""\bread\(\s*["']([^"'/]+)["']\s*\)""")
        named: set[str] = set()
        for path in (REPO_ROOT / "tests").glob("*.py"):
            named.update(pattern.findall(path.read_text(encoding="utf-8")))
        self.assertIn(".gitignore", named)
        missing = sorted(name for name in named if not self.covered(name))
        self.assertEqual(missing, [], "add these to MANIFEST.in")

    def test_wheel_still_ships_the_profiles(self):
        with (REPO_ROOT / "pyproject.toml").open("rb") as handle:
            config = tomllib.load(handle)
        data = config["tool"]["setuptools"]["package-data"]["tools.pinmapgen"]
        self.assertIn("profiles/*.toml", data)
        self.assertEqual(config["project"].get("dependencies", []), [],
                         "the runtime must stay standard-library only")


class TestDocumentationMatchesTheCode(unittest.TestCase):
    def test_every_diagnostic_code_is_documented_with_its_name(self):
        doc = read("docs/diagnostics.md")
        for code, (slug, _severity) in CODES.items():
            with self.subTest(code=code):
                self.assertRegex(
                    doc, rf"\| `{code}` \| `{re.escape(slug)}` \|",
                )

    def test_documentation_names_no_code_that_does_not_exist(self):
        for rel in ("docs/diagnostics.md", "docs/troubleshooting.md",
                    "docs/output-formats.md", "docs/usage.md", "README.md",
                    "USER_GUIDE.md", "CHANGELOG.md",
                    "docs/releases/0.6.0/MIGRATION_GUIDE.md"):
            path = REPO_ROOT / rel
            if not path.is_file():
                continue
            mentioned = set(re.findall(r"`([FEWNI]\d{3})`", read(rel)))
            with self.subTest(doc=rel):
                self.assertEqual(mentioned - set(CODES), set())

    def test_exit_codes_are_documented_consistently(self):
        help_text = run_cli("--help").stdout
        self.assertIn("Exit status", help_text)
        for flag in ("--strict", "--allow-errors", "--allow-numeric-pins",
                     "--ignore-pin", "--diagnostics-file"):
            self.assertIn(flag, help_text)
            self.assertIn(flag, read("docs/diagnostics.md"))
            self.assertIn(flag, read("docs/usage.md"))
        for doc in ("README.md", "docs/usage.md", "USER_GUIDE.md",
                    "docs/troubleshooting.md", "docs/faq.md",
                    "docs/workflows.md"):
            text = read(doc)
            with self.subTest(doc=doc):
                self.assertNotRegex(text, r"exit(?: code)? 2\b[^.\n]*validation")
                self.assertNotIn("(exit 2, no output written)", text)
                self.assertNotIn("Warnings never block generation", text)

    def test_readme_has_no_stale_version_or_test_count(self):
        readme = read("README.md")
        self.assertNotIn("0.1.0", readme)
        self.assertNotRegex(readme, r"\(\d+ tests\)")
        self.assertIn("CHANGELOG.md", readme)

    def test_shim_removal_note_names_no_unreleased_past_version(self):
        from tools.pinmapgen import normalize

        self.assertIn("DEPRECATED", normalize.__doc__)
        self.assertNotRegex(normalize.__doc__, r"removal in v0\.2\.0")
        self.assertNotIn("removal in v0.2.0", read("docs/faq.md"))
        self.assertIn("0.8.0", normalize.__doc__)
        # ... and the shim itself is still there in 0.6.0.
        self.assertTrue(callable(normalize.get_mcu_profile))

    def test_output_format_reference_matches_real_output(self):
        doc = read("docs/output-formats.md")
        self.assertNotIn("PINMAP_ARDUINO_H\n", doc)
        self.assertNotIn("Generated from:", doc)
        self.assertIn("PINMAP_ARDUINO_RP2040_U1_H", doc)
        self.assertIn("schema_version", doc)
        self.assertIn("pinmap.manifest.json", doc)

    def test_ulp_changes_are_not_claimed_as_tested(self):
        guide = read("docs/FUSION_TEST_GUIDE.md")
        self.assertIn("not yet run in Fusion", guide)
        self.assertIn("Not yet run inside", read("CHANGELOG.md"))


if __name__ == "__main__":
    unittest.main()
