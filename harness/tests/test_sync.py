"""Unit tests for harness/sync.py (stdlib unittest: no extra deps)."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))

import sync  # noqa: E402

SHIPPED_COUNT = len(sync.ENGINE_FILES) + len(sync.HOST_CONFIGS)


def _empty_target(workdir: str) -> Path:
    """A new directory standing in for a template or a project without the harness."""
    target = Path(workdir) / "project"
    target.mkdir()
    return target


def _described(changes: list[sync.Change]) -> list[tuple[Path, Path | None, str]]:
    return [(change.path, change.source, change.reason) for change in changes]


class SyncTest(unittest.TestCase):
    def setUp(self) -> None:
        workdir = tempfile.TemporaryDirectory()
        self.addCleanup(workdir.cleanup)
        self.target = Path(workdir.name) / "project"
        self.target.mkdir()  # an empty stand-in for a template

    def _sync(self) -> None:
        sync.apply(sync.differences(HARNESS, self.target))

    def test_copies_the_engine_and_the_host_configs(self) -> None:
        shipped = {self.target / "tools/harness" / rel: (HARNESS / rel).read_bytes() for rel in sync.ENGINE_FILES}
        shipped |= {self.target / rel: (HARNESS / "hosts" / rel).read_bytes() for rel in sync.HOST_CONFIGS}
        self.assertTrue(shipped)  # Arrange: the shipping list is not empty

        self._sync()  # Act

        for path, content in shipped.items():  # Assert
            with self.subTest(path=path.relative_to(self.target)):
                self.assertEqual(path.read_bytes(), content)
        for rel in ("tools/harness/gate", ".githooks/commit-msg"):
            with self.subTest(executable=rel):
                self.assertTrue(os.access(self.target / rel, os.X_OK))
        self.assertFalse(os.access(self.target / "tools/harness/gate.py", os.X_OK))

    def test_a_synced_target_shows_no_differences(self) -> None:
        self._sync()  # Arrange

        self.assertEqual(sync.differences(HARNESS, self.target), [])  # Act + Assert

    def test_reports_a_changed_file(self) -> None:
        self._sync()  # Arrange
        engine = self.target / "tools/harness/rules_engine.py"
        engine.write_bytes(b"# drifted\n")

        changes = sync.differences(HARNESS, self.target)  # Act

        self.assertEqual(_described(changes), [(engine, HARNESS / "rules_engine.py", "update")])  # Assert

    def test_a_lost_executable_bit_is_drift_and_comes_back(self) -> None:
        self._sync()  # Arrange
        gate = self.target / "tools/harness/gate"
        gate.chmod(0o644)

        changes = sync.differences(HARNESS, self.target)  # Act

        self.assertEqual(_described(changes), [(gate, HARNESS / "gate", "set executable")])  # Assert
        sync.apply(changes)
        self.assertTrue(os.access(gate, os.X_OK))
        self.assertEqual(sync.differences(HARNESS, self.target), [])

    def test_reports_a_missing_file_and_a_stale_one(self) -> None:
        self._sync()  # Arrange
        (self.target / ".codex/hooks.json").unlink()
        stale = self.target / "tools/harness/retired_rule.py"
        stale.write_text("x", encoding="utf-8")

        changes = sync.differences(HARNESS, self.target)  # Act

        self.assertEqual(_described(changes), [  # Assert
            (self.target / ".codex/hooks.json", HARNESS / "hosts/.codex/hooks.json", "create"),
            (stale, None, "stale, remove"),
        ])

    def test_removes_stale_files_but_keeps_what_the_project_owns(self) -> None:
        self._sync()  # Arrange
        harness = self.target / "tools/harness"
        owned = [harness / "rules.local.json", harness / "tests/test_local_rules.py", harness / "__pycache__/gate.pyc"]
        for path in owned:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("keep", encoding="utf-8")
        stale = harness / "retired_rule.py"
        stale.write_text("x", encoding="utf-8")

        self._sync()  # Act

        self.assertFalse(stale.exists())  # Assert
        for path in owned:
            with self.subTest(path=path.relative_to(self.target)):
                self.assertEqual(path.read_text(encoding="utf-8"), "keep")
        self.assertEqual(sync.differences(HARNESS, self.target), [])


class SyncMainTest(unittest.TestCase):
    def _main(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return sync.main(list(argv)), out.getvalue()

    def test_check_reports_drift_and_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            target = _empty_target(workdir)

            code, out = self._main("--check", "--target", str(target))  # Act

            self.assertEqual(code, 1)  # Assert
            self.assertIn("rules_engine.py: create", out)
            self.assertFalse((target / "tools").exists())

    def test_syncs_a_target_then_checks_clean(self) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            target = _empty_target(workdir)

            code, out = self._main("--target", str(target))

            self.assertEqual(code, 0)
            self.assertIn(f"updated {SHIPPED_COUNT} file(s)", out)

            code, out = self._main("--check", "--target", str(target))

            self.assertEqual(code, 0)
            self.assertIn("up to date", out)

    def test_refuses_a_target_that_does_not_exist(self) -> None:
        """A typo in --target must not grow a harness in a new directory."""
        with tempfile.TemporaryDirectory() as workdir:
            missing = Path(workdir) / "missing"

            code, out = self._main("--target", str(missing))

            self.assertEqual(code, 2)
            self.assertIn("not a directory", out)
            self.assertEqual(list(Path(workdir).iterdir()), [])

    def test_finds_the_templates_of_this_repository(self) -> None:
        templates = sync.template_dirs(sync.REPO_ROOT)

        self.assertTrue(templates)
        for path in templates:
            with self.subTest(template=path.name):
                self.assertEqual(path.parent, sync.REPO_ROOT / "templates")

    def test_without_templates_or_targets_there_is_nothing_to_sync(self) -> None:
        with tempfile.TemporaryDirectory() as workdir, mock.patch.object(sync, "REPO_ROOT", Path(workdir)):
            self.assertEqual(sync.template_dirs(Path(workdir)), [])

            code, out = self._main()

            self.assertEqual(code, 2)
            self.assertIn("no templates/ directory", out)


if __name__ == "__main__":
    unittest.main()
