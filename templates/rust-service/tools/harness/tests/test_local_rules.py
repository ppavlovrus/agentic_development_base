"""Rules this project adds in tools/harness/rules.local.json (never synced)."""

import sys
import unittest
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))

from rules_engine import PROJECT_ROOT  # noqa: E402
from write_guard import write_problems  # noqa: E402

CWD = str(PROJECT_ROOT)
PRINTLN_RULE = "rust.no-println-in-libs"
PRINTLN_LINE = 'println!("hi")'


def _may_print(path: Path) -> bool:
    """Binaries may print: a crate's main.rs, its bin/ targets and its tests."""
    name = path.relative_to(PROJECT_ROOT).as_posix()
    return name.endswith("/src/main.rs") or "/src/bin/" in name or "/tests/" in name


def _rule_ids(problems: list[str]) -> list[str]:
    return [problem.split(":", 1)[0] for problem in problems]


class PrintlnRuleTest(unittest.TestCase):
    def test_rejects_println_in_library_code_only(self) -> None:
        bad = {"file_path": "crates/domain/src/entities/task.rs", "old_string": "x", "new_string": PRINTLN_LINE}
        good = {"file_path": "crates/server/src/main.rs", "old_string": "x", "new_string": PRINTLN_LINE}
        self.assertTrue(write_problems("Edit", bad, CWD))
        self.assertEqual(write_problems("Edit", good, CWD), [])

    def test_covers_every_library_file_of_every_crate(self) -> None:
        """Checked against the real sources, so no crate or file escapes the rule."""
        # pathlib's `**` is recursive (unlike the rule masks): src/ itself and every depth below.
        sources = sorted(PROJECT_ROOT.glob("crates/*/src/**/*.rs"))
        sources += sorted(PROJECT_ROOT.glob("crates/*/tests/**/*.rs"))
        libraries = [path for path in sources if not _may_print(path)]
        binaries = [path for path in sources if _may_print(path)]
        # Arrange: there is a file directly in src/ (lib.rs and its neighbours)
        # as well as a nested one — the two shapes the glob must both cover.
        self.assertTrue(any(path.parent.name == "src" for path in libraries))
        self.assertTrue(any(path.parent.name != "src" for path in libraries))

        for path in libraries:
            payload = {"file_path": str(path), "content": PRINTLN_LINE}
            with self.subTest(path=path.relative_to(PROJECT_ROOT).as_posix()):  # Act + Assert
                self.assertEqual(_rule_ids(write_problems("Write", payload, CWD)), [PRINTLN_RULE])
        for path in binaries:
            payload = {"file_path": str(path), "content": PRINTLN_LINE}
            with self.subTest(path=path.relative_to(PROJECT_ROOT).as_posix()):
                self.assertEqual(_rule_ids(write_problems("Write", payload, CWD)), [])


if __name__ == "__main__":
    unittest.main()
