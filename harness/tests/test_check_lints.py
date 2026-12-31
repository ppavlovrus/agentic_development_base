"""Unit tests for harness/check_lints.py (stdlib unittest: no extra deps)."""

import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

if sys.version_info < (3, 11):
    raise unittest.SkipTest("check_lints needs Python 3.11 (tomllib)")

import tomllib  # noqa: E402

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))

import check_lints  # noqa: E402

SKILL_TEXT = """\
### Tooling

```toml
[unrelated]
key = "value"
```

### Lint table {#lints}

Prose before the block.

```toml
[lints.rust]
# a toml comment inside the block: not a heading
unsafe_code = "forbid"

[lints.clippy]
all = { level = "warn", priority = -1 }
```

With `clippy.toml` next to the manifest: `max-fn-params-bools = 0`,
`allow-print-in-tests = true`.

```toml
[lints.rust]
unsafe_code = "allow"
```

### Debugging
"""


class ReferenceParsersTest(unittest.TestCase):
    def test_lints_come_from_the_first_toml_block_of_the_lint_section(self) -> None:
        lints = check_lints.reference_lints(SKILL_TEXT)  # Act

        self.assertEqual(lints, {  # Assert
            "rust": {"unsafe_code": "forbid"},
            "clippy": {"all": {"level": "warn", "priority": -1}},
        })

    def test_clippy_settings_come_from_the_paragraph_naming_clippy_toml(self) -> None:
        settings = check_lints.reference_clippy_settings(SKILL_TEXT)

        self.assertEqual(settings, {"max-fn-params-bools": 0, "allow-print-in-tests": True})

    def test_a_lint_section_without_a_complete_table_is_an_error(self) -> None:
        for text in (
            "### Lint table\n\nNo block here.\n",
            '### Lint table\n\n```toml\n[lints.rust]\nunsafe_code = "forbid"\n```\n',
            "### Tooling\n\n```toml\n[lints.rust]\n```\n",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                check_lints.reference_lints(text)

    def test_no_quoted_clippy_setting_is_an_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "clippy.toml"):
            check_lints.reference_clippy_settings("### Lint table\n\nSee `clippy.toml`.\n")


class ManifestTest(unittest.TestCase):
    def test_crate_and_workspace_tables_are_both_read(self) -> None:
        crate = tomllib.loads('[lints.rust]\nunsafe_code = "forbid"')
        workspace = tomllib.loads('[workspace.lints.rust]\nunsafe_code = "forbid"')

        self.assertEqual(check_lints.manifest_lints(crate), check_lints.manifest_lints(workspace))

    def test_a_manifest_without_its_own_table_is_an_error(self) -> None:
        for text in ('[package]\nname = "x"', "[lints]\nworkspace = true"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, r"no \[lints\]"):
                check_lints.manifest_lints(tomllib.loads(text))


class LintDifferencesTest(unittest.TestCase):
    def test_order_and_comments_are_not_drift(self) -> None:
        wanted = {"clippy": {"a": "warn", "b": "allow"}}
        same = check_lints.manifest_lints(tomllib.loads('[lints.clippy]\n# why\nb = "allow"  # trailing\na = "warn"\n'))

        self.assertEqual(check_lints.lint_differences(wanted, same), [])

    def test_every_difference_is_named(self) -> None:
        expected = {
            "rust": {"kept": "warn", "changed": "warn", "gone": "warn"},
            "clippy": {"group": {"level": "warn", "priority": -1}},
        }
        actual = {
            "rust": {"kept": "warn", "changed": "allow", "added": "warn"},
            "clippy": {"group": {"level": "allow", "priority": -1}},
        }

        self.assertEqual(check_lints.lint_differences(expected, actual), [
            "rust.gone: missing",
            "rust.added: not in the skill",
            "clippy.group: {'level': 'allow', 'priority': -1} in the template, "
            "{'level': 'warn', 'priority': -1} in the skill",
            "rust.changed: 'allow' in the template, 'warn' in the skill",
        ])


class LintDriftTest(unittest.TestCase):
    def setUp(self) -> None:
        workdir = tempfile.TemporaryDirectory()
        self.addCleanup(workdir.cleanup)
        # Shaped like this repository: the real skill text and one in-sync template.
        self.repo = Path(workdir.name)
        reference = self.repo / check_lints.SKILL_REFERENCE
        reference.parent.mkdir(parents=True)
        shutil.copy(check_lints.REPO_ROOT / check_lints.SKILL_REFERENCE, reference)
        self.template = self.repo / "templates" / "sample"
        self.template.mkdir(parents=True)
        for name in ("Cargo.toml", "clippy.toml"):
            shutil.copy(check_lints.REPO_ROOT / "templates" / "rust-cli" / name, self.template / name)

    def _rewrite(self, name: str, old: str, new: str) -> None:
        path = self.template / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)  # the edit below must really happen
        path.write_text(text.replace(old, new), encoding="utf-8")

    def test_an_in_sync_repo_has_no_drift(self) -> None:
        self.assertEqual(check_lints.lint_drift(self.repo), [])

    def test_drift_is_reported_per_template_and_file(self) -> None:
        self._rewrite("Cargo.toml", 'todo = "warn"', 'todo = "allow"')
        self._rewrite("clippy.toml", "max-fn-params-bools = 0", "max-fn-params-bools = 3")

        self.assertEqual(check_lints.lint_drift(self.repo), [
            "templates/sample: clippy.todo: 'allow' in the template, 'warn' in the skill",
            "templates/sample/clippy.toml: clippy.max-fn-params-bools: 3 in the template, 0 in the skill",
        ])

    def test_main_exits_1_on_drift_and_names_the_file(self) -> None:
        (self.template / "clippy.toml").write_text("max-fn-params-bools = 0\n", encoding="utf-8")
        out = io.StringIO()

        with contextlib.redirect_stdout(out):
            code = check_lints.main(self.repo)

        self.assertEqual(code, 1)
        self.assertIn("templates/sample/clippy.toml: clippy.allow-print-in-tests: missing", out.getvalue())

    def test_main_exits_2_without_templates(self) -> None:
        shutil.rmtree(self.repo / "templates")
        out = io.StringIO()

        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = check_lints.main(self.repo)

        self.assertEqual(code, 2)

    def test_every_template_of_this_repository_matches_the_skill(self) -> None:
        self.assertTrue(check_lints.template_dirs(check_lints.REPO_ROOT))  # otherwise the check is vacuous

        self.assertEqual(check_lints.lint_drift(check_lints.REPO_ROOT), [])


if __name__ == "__main__":
    unittest.main()
