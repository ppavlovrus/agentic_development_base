"""Rules this project adds in tools/harness/rules.local.json (never synced)."""

import sys
import unittest
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))

from rules_engine import PROJECT_ROOT, default_rules, violations  # noqa: E402
from write_guard import write_problems  # noqa: E402

CWD = str(PROJECT_ROOT)


class PrintlnRuleTest(unittest.TestCase):
    def test_rejects_println_in_library_code_only(self) -> None:
        bad = {"file_path": "crates/domain/src/entities/task.rs", "old_string": "x", "new_string": 'println!("hi")'}
        good = {"file_path": "crates/server/src/main.rs", "old_string": "x", "new_string": 'println!("hi")'}
        self.assertTrue(write_problems("Edit", bad, CWD))
        self.assertEqual(write_problems("Edit", good, CWD), [])


if __name__ == "__main__":
    unittest.main()
