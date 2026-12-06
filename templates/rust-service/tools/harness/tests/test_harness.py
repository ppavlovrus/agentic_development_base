"""Unit tests for the enforcement harness (stdlib unittest: no extra deps)."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
PROJECT_ROOT = HARNESS.parent.parent
sys.path.insert(0, str(HARNESS))

from commit_message import COMMIT_RULE, is_valid_subject  # noqa: E402
from rules_engine import added_lines, load_rules  # noqa: E402
from shell_guard import (  # noqa: E402
    EXPLICIT_MESSAGE_HINT,
    FORCE_PUSH_HINT,
    HOOKS_PATH_HINT,
    NO_VERIFY_HINT,
    PROTECTED_BRANCH_HINT,
    shell_problems,
)
from write_guard import write_problems  # noqa: E402

CWD = str(PROJECT_ROOT)


def run_gate(payload: dict) -> subprocess.CompletedProcess:
    """Feed a hook payload to gate.py the way the agent host would."""
    return subprocess.run(
        [sys.executable, str(HARNESS / "gate.py")],
        input=json.dumps(payload).encode("utf-8"),
        capture_output=True,
        cwd=CWD,
    )


class CommitMessageTest(unittest.TestCase):
    def test_accepts_one_line_conventional_subjects(self) -> None:
        for message in (
            "feat: add health endpoint",
            "fix(api): return 429 when the limit is exceeded",
            "refactor(db)!: change the tasks schema",
            "chore: bump dependencies\n",
        ):
            with self.subTest(message=message):
                self.assertTrue(is_valid_subject(message))

    def test_rejects_other_shapes(self) -> None:
        for message in (
            "Fix bug",
            "wip: stuff",
            "feat:no space",
            "feat: title\n\nbody",
            "feature: x",
            "",
        ):
            with self.subTest(message=message):
                self.assertFalse(is_valid_subject(message))

    def test_accepts_git_generated_messages(self) -> None:
        for message in ("Merge branch 'feature/x'", "fixup! feat: add health", 'Revert "feat: add health"'):
            with self.subTest(message=message):
                self.assertTrue(is_valid_subject(message))


class ShellGuardCommitTest(unittest.TestCase):
    def test_allows_checkable_conventional_commits(self) -> None:
        for command in (
            'git commit -m "fix(api): return 429 when the limit is exceeded"',
            'cargo fmt --all && git commit -am "chore: apply formatting"',
            'git commit -m"fix: typo in docs"',
            'git commit --message="feat: add note endpoint"',
            'git commit --message "docs: update readme"',
            "cat > notes.txt <<'EOF'\nhello\nEOF\ngit add notes.txt && git commit -m \"fix: add notes\"",
        ):
            with self.subTest(command=command):
                self.assertEqual(shell_problems(command, CWD), [])

    def test_rejects_non_conventional_message(self) -> None:
        problems = shell_problems('git commit -m "update"', CWD)  # Arrange + Act
        self.assertEqual(problems, [COMMIT_RULE])  # Assert

    def test_rejects_hook_bypass(self) -> None:
        for command in ('git commit --no-verify -m "fix: x"', 'git commit -n -m "fix: x"'):
            with self.subTest(command=command):
                self.assertEqual(shell_problems(command, CWD), [NO_VERIFY_HINT])

    def test_rejects_messages_the_harness_cannot_see(self) -> None:
        for command in (
            "git commit <<'MSG'\nupdate\nMSG",
            'git commit -F message.txt',
            'git commit -m "fix: x" -m "longer body"',
            "git commit --amend",
        ):
            with self.subTest(command=command):
                self.assertEqual(shell_problems(command, CWD), [EXPLICIT_MESSAGE_HINT])

    def test_allows_amend_with_no_edit(self) -> None:
        self.assertEqual(shell_problems("git commit --amend --no-edit", CWD), [])

    def test_ignores_non_git_commands(self) -> None:
        for command in ("cargo test --workspace", "ls -la | grep target", "echo hello"):
            with self.subTest(command=command):
                self.assertEqual(shell_problems(command, CWD), [])

    def test_global_options_do_not_hide_the_subcommand(self) -> None:
        for command in (
            'git --git-dir .git2 commit --no-verify -m "fix: x"',
            'git -C subdir push --force origin feature/x',
        ):
            with self.subTest(command=command):
                problems = shell_problems(command, CWD)
                self.assertTrue(problems)


class ShellGuardPushTest(unittest.TestCase):
    def test_rejects_force_push_in_all_shapes(self) -> None:
        for command in (
            "git push --force origin feature/x",
            "git push -f origin feature/x",
            "git push -uf origin feature/x",
            "git push origin +main:main",
            "git push --mirror",
        ):
            with self.subTest(command=command):
                self.assertIn(FORCE_PUSH_HINT, shell_problems(command, CWD))

    def test_allows_force_with_lease_on_own_branch(self) -> None:
        command = "git push --force-with-lease origin feature/x"
        self.assertEqual(shell_problems(command, CWD), [])

    def test_rejects_push_to_protected_branches(self) -> None:
        for command in ("git push origin main", "git push origin master"):
            with self.subTest(command=command):
                self.assertEqual(shell_problems(command, CWD), [PROTECTED_BRANCH_HINT])

    def test_push_without_refspec_uses_current_branch(self) -> None:
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "-q", "-b", "main", "."], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "--allow-empty", "-m", "chore: init"], cwd=repo, check=True)

            for command in ("git push", "git push --all", "git push origin HEAD"):
                with self.subTest(command=command):
                    self.assertEqual(shell_problems(command, repo), [PROTECTED_BRANCH_HINT])

            subprocess.run(["git", "checkout", "-q", "-b", "feature/x"], cwd=repo, check=True)
            for command in ("git push", "git push origin HEAD"):
                with self.subTest(command=command):
                    self.assertEqual(shell_problems(command, repo), [])


class ShellGuardHooksPathTest(unittest.TestCase):
    def test_rejects_hookspath_changes(self) -> None:
        for command in (
            "git config core.hooksPath /dev/null",
            'git -c core.hooksPath=/x commit -m "fix: x"',
            "git --git-dir=.git config core.hooksPath .nohooks",
        ):
            with self.subTest(command=command):
                self.assertIn(HOOKS_PATH_HINT, shell_problems(command, CWD))

    def test_allows_reading_hookspath(self) -> None:
        for command in ("git config --get core.hooksPath", "git config core.hooksPath"):
            with self.subTest(command=command):
                self.assertEqual(shell_problems(command, CWD), [])


class WriteGuardTest(unittest.TestCase):
    def test_rejects_dbg_macro_in_rust_code(self) -> None:
        payload = {"file_path": "crates/app/src/lib.rs", "content": "fn main() {\n    dbg!(42);\n}\n"}
        problems = write_problems("Write", payload, CWD)  # Arrange + Act
        self.assertTrue(problems and problems[0].startswith("rust.no-dbg"))  # Assert

    def test_rejects_println_in_library_code_only(self) -> None:
        bad = {"file_path": "crates/domain/src/entities/task.rs", "old_string": "x", "new_string": 'println!("hi")'}
        good = {"file_path": "crates/server/src/main.rs", "old_string": "x", "new_string": 'println!("hi")'}
        self.assertTrue(write_problems("Edit", bad, CWD))
        self.assertEqual(write_problems("Edit", good, CWD), [])

    def test_rejects_secrets_everywhere(self) -> None:
        payload = {"file_path": "notes.txt", "content": "aws key AKIAIOSFODNN7EXAMPLE here"}
        problems = write_problems("Write", payload, CWD)
        self.assertTrue(problems and problems[0].startswith("secrets."))

    def test_ignores_preexisting_violations(self) -> None:
        lib = PROJECT_ROOT / "crates/app/src/moved.rs"
        before = 'fn a() {\n    println!("old");\n}\n'
        after = 'fn a() {\n    println!("old");\n}\nfn b() {}\n'
        self.assertEqual(added_lines(before, after), ["fn b() {}"])
        payload = {"file_path": str(lib), "content": after}
        lib.parent.mkdir(parents=True, exist_ok=True)
        lib.write_text(before, encoding="utf-8")
        try:
            self.assertEqual(write_problems("Write", payload, CWD), [])
        finally:
            lib.unlink(missing_ok=True)

    def test_ignores_paths_outside_the_project(self) -> None:
        payload = {"file_path": "/tmp/elsewhere/lib.rs", "content": "dbg!(1);\n"}
        self.assertEqual(write_problems("Write", payload, CWD), [])

    def test_checks_apply_patch_payloads(self) -> None:
        patch = (
            "*** Begin Patch\n"
            "*** Update File: crates/app/src/lib.rs\n"
            "@@\n"
            " fn a() {}\n"
            "+dbg!(1);\n"
            "*** End Patch\n"
        )
        problems = write_problems("apply_patch", {"command": patch}, CWD)  # Arrange + Act
        self.assertTrue(problems and problems[0].startswith("rust.no-dbg"))  # Assert

    def test_unknown_write_formats_pass_through(self) -> None:
        payload = {"notebook_path": "/tmp/notes.ipynb", "changes": []}
        self.assertEqual(write_problems("NotebookEdit", payload, CWD), [])


class GateTest(unittest.TestCase):
    def test_blocks_bad_commit_before_git_runs(self) -> None:
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                   "tool_input": {"command": 'git commit -m "update"'}, "cwd": CWD}
        result = run_gate(payload)  # Act
        self.assertEqual(result.returncode, 2)  # Assert
        self.assertIn("Commit message", result.stderr.decode("utf-8"))

    def test_allows_a_passing_write(self) -> None:
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Write",
                   "tool_input": {"file_path": "crates/app/src/lib.rs", "content": "pub fn ok() {}\n"},
                   "cwd": CWD}
        self.assertEqual(run_gate(payload).returncode, 0)

    def test_fails_closed_on_broken_payload(self) -> None:
        result = subprocess.run(
            [sys.executable, str(HARNESS / "gate.py")],
            input=b"not json at all",
            capture_output=True,
            cwd=CWD,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("could not evaluate", result.stderr.decode("utf-8"))


class RulesRegistryTest(unittest.TestCase):
    def test_registry_loads_and_every_rule_is_complete(self) -> None:
        rules = load_rules()  # Act
        self.assertGreaterEqual(len(rules), 4)  # Assert
        for rule in rules:
            with self.subTest(rule=rule["id"]):
                self.assertTrue(rule["applies"] and rule["fix"])


if __name__ == "__main__":
    unittest.main()
