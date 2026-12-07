"""Unit tests for the enforcement harness (stdlib unittest: no extra deps)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HARNESS = Path(__file__).resolve().parents[1]
PROJECT_ROOT = HARNESS.parent.parent
sys.path.insert(0, str(HARNESS))

import gate  # noqa: E402
from commit_message import COMMIT_RULE, is_valid_subject  # noqa: E402
from rules_check import parse_diff  # noqa: E402
from rules_engine import added_lines, default_rules, load_rules, violations  # noqa: E402
from shell_guard import (  # noqa: E402
    EXPLICIT_DESTINATION_HINT,
    EXPLICIT_MESSAGE_HINT,
    FORCE_PUSH_HINT,
    HOOKS_PATH_HINT,
    NO_VERIFY_HINT,
    PROTECTED_BRANCH_HINT,
    shell_problems,
)
from write_guard import _COVERED_TOOLS, write_problems  # noqa: E402

CWD = str(PROJECT_ROOT)


def _make_repo(path: str, branch: str = "feature/x") -> None:
    """Temp git repo: one commit on main, then a checked-out working branch."""
    subprocess.run(["git", "init", "-q", "-b", "main", "."], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=path, check=True)
    subprocess.run(["git", "commit", "--allow-empty", "-m", "chore: init"], cwd=path, check=True)
    if branch != "main":
        subprocess.run(["git", "checkout", "-q", "-b", branch], cwd=path, check=True)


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
            "feat: title\n\nbody wrapped at seventy-two characters is fine",
        ):
            with self.subTest(message=message):
                self.assertTrue(is_valid_subject(message))

    def test_rejects_other_shapes(self) -> None:
        for message in (
            "Fix bug",
            "wip: stuff",
            "feat:no space",
            "feature: x",
            "",
            "update\n\nbody",
            "fix: x\n\n" + "x" * 73,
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
            'git commit -m "fix: x" -m "longer body"',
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
            "git commit --amend",
        ):
            with self.subTest(command=command):
                self.assertEqual(shell_problems(command, CWD), [EXPLICIT_MESSAGE_HINT])

    def test_second_message_flag_may_carry_a_body(self) -> None:
        self.assertEqual(shell_problems('git commit -m "fix: x" -m "Body line"', CWD), [])
        self.assertEqual(shell_problems('git commit -m "update" -m "Body line"', CWD), [COMMIT_RULE])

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
            _make_repo(repo, branch="main")
            for command in ("git push", "git push origin HEAD"):
                with self.subTest(command=command):
                    self.assertEqual(shell_problems(command, repo), [PROTECTED_BRANCH_HINT])

            subprocess.run(["git", "checkout", "-q", "-b", "feature/x"], cwd=repo, check=True)
            for command in ("git push", "git push origin HEAD"):
                with self.subTest(command=command):
                    self.assertEqual(shell_problems(command, repo), [])

    def test_rejects_ambiguous_push_destinations(self) -> None:
        with tempfile.TemporaryDirectory() as repo:
            _make_repo(repo)
            # --all pushes every local branch, including protected ones.
            for command in ("git push --all", "git push --tags --all"):
                with self.subTest(command=command):
                    self.assertIn(EXPLICIT_DESTINATION_HINT, shell_problems(command, repo))
            # push.default=matching makes even a bare push multi-branch.
            subprocess.run(["git", "config", "push.default", "matching"], cwd=repo, check=True)
            self.assertIn(EXPLICIT_DESTINATION_HINT, shell_problems("git push", repo))
            subprocess.run(["git", "config", "push.default", "simple"], cwd=repo, check=True)
            self.assertEqual(shell_problems("git push", repo), [])

    def test_allows_push_dry_run(self) -> None:
        # For push, -n is --dry-run (harmless); --no-verify is the long form.
        for command in ("git push -n origin feature/x", "git push --dry-run origin feature/x"):
            with self.subTest(command=command):
                self.assertEqual(shell_problems(command, CWD), [])

    def test_git_mentioned_as_an_argument_is_not_a_call(self) -> None:
        for command in ("echo git push --force", "echo 'git push --force'", "cargo run -- git push --force"):
            with self.subTest(command=command):
                self.assertEqual(shell_problems(command, CWD), [])
        for command in (
            "env git push --force origin feature/x",
            "FOO=1 git push --force origin feature/x",
            "env -u VAR git push --force origin feature/x",
            "env FOO=1 git push --force origin feature/x",
            "sudo git push --force origin feature/x",
            "sudo -u root git push --force origin feature/x",
            "sudo -n git push --force origin feature/x",
            "nice -n 5 git push --force origin feature/x",
        ):
            with self.subTest(command=command):
                self.assertIn(FORCE_PUSH_HINT, shell_problems(command, CWD))

    def test_wrapper_command_with_a_different_program_is_not_a_git_call(self) -> None:
        # `sudo grep git push` runs grep; git is its argument.
        self.assertEqual(shell_problems("sudo grep git push --force", CWD), [])

    def test_push_in_a_different_repository_is_checked_there(self) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            source, other = Path(workdir) / "src", Path(workdir) / "other"
            source.mkdir()
            other.mkdir()
            _make_repo(str(source))
            _make_repo(str(other), branch="main")
            for command in (
                f"cd {other} && git push",
                f"git -C {other} push",
                f"cd {other} && git push origin main",
            ):
                with self.subTest(command=command):
                    self.assertEqual(shell_problems(command, str(source)), [PROTECTED_BRANCH_HINT])

    def test_cd_with_a_tilde_resolves_home(self) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            source, home = Path(workdir) / "src", Path(workdir) / "home"
            source.mkdir()
            home.mkdir()
            _make_repo(str(home), branch="main")  # HOME repo sits on main
            _make_repo(str(source))
            with mock.patch.dict(os.environ, {"HOME": str(home)}):
                for command in ("cd ~ && git push", "git -C ~/ push"):
                    with self.subTest(command=command):
                        self.assertEqual(
                            shell_problems(command, str(source)), [PROTECTED_BRANCH_HINT]
                        )

    def test_allows_dry_run_to_a_protected_branch(self) -> None:
        # A dry run mutates nothing, so destination checks do not apply.
        for command in ("git push -n origin main", "git push --dry-run origin main"):
            with self.subTest(command=command):
                self.assertEqual(shell_problems(command, CWD), [])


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
        with tempfile.TemporaryDirectory() as root:  # never touch the working copy
            lib = Path(root) / "crates/app/src/moved.rs"
            before = 'fn a() {\n    println!("old");\n}\n'
            after = 'fn a() {\n    println!("old");\n}\nfn b() {}\n'
            self.assertEqual(added_lines(before, after), ["fn b() {}"])  # Arrange
            lib.parent.mkdir(parents=True)
            lib.write_text(before, encoding="utf-8")
            payload = {"file_path": str(lib), "content": after}
            self.assertEqual(write_problems("Write", payload, root, root=Path(root)), [])  # Act+Assert

    def test_known_write_tool_with_opaque_payload_fails_closed(self) -> None:
        payload = {"file_path": "crates/app/src/lib.rs", "contents": "dbg!(1);\n"}  # wrong field
        problems = write_problems("Write", payload, CWD)  # Arrange + Act
        self.assertTrue(problems and problems[0].startswith("write.unsupported-payload"))  # Assert

    def test_apply_patch_payload_without_markers_fails_closed(self) -> None:
        problems = write_problems("apply_patch", {"input": "not a patch"}, CWD)
        self.assertTrue(problems and problems[0].startswith("write.unsupported-payload"))

    def test_edits_with_foreign_keys_fail_closed(self) -> None:
        payload = {"file_path": "notes.txt", "edits": [{"newText": "AKIAIOSFODNN7EXAMPLE"}]}
        problems = write_problems("MultiEdit", payload, CWD)  # Arrange + Act
        self.assertTrue(problems and problems[0].startswith("write.unsupported-payload"))  # Assert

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

    def test_secret_findings_do_not_quote_the_secret(self) -> None:
        rules = list(default_rules())
        problems = violations(rules, "notes.txt", ["aws key AKIAIOSFODNN7EXAMPLE here"])
        self.assertTrue(problems)
        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", problems[0])

    def test_non_secret_findings_still_quote_the_line(self) -> None:
        problems = violations(list(default_rules()), "crates/app/src/lib.rs", ["    dbg!(42);"])
        self.assertTrue(problems)
        self.assertIn("dbg!(42);", problems[0])
        self.assertIn("added line 1", problems[0])

    def test_secret_rules_cover_migrations(self) -> None:
        problems = violations(list(default_rules()), "migrations/0001_seed.sql", ["key AKIAIOSFODNN7EXAMPLE"])
        self.assertTrue(any(problem.startswith("secrets.") for problem in problems))

    def test_harness_test_fixtures_are_exempt_from_secrets(self) -> None:
        rules = list(default_rules())
        for path in (
            "tools/harness/tests/test_harness.py",
            "templates/rust-service/tools/harness/tests/test_harness.py",
        ):
            with self.subTest(path=path):
                self.assertEqual(violations(rules, path, ["AKIAIOSFODNN7EXAMPLE"]), [])


class RulesCheckParserTest(unittest.TestCase):
    def test_parses_plus_prefixed_content_and_quoted_paths(self) -> None:
        diff = "\n".join([
            "diff --git a/notes.md b/notes.md",
            "index 111..222 100644",
            "--- a/notes.md",
            "+++ b/notes.md",
            "@@ -1 +1,2 @@",
            " keep",
            "++added line that starts with a plus",
            'diff --git "a/спец имя.rs" "b/спец имя.rs"',
            "index 111..222 100644",
            '--- "a/спец имя.rs"',
            '+++ "b/спец имя.rs"',
            "@@ -0,0 +1 @@",
            "+let x = 1;",
        ])
        changes = parse_diff(diff)  # Act
        self.assertEqual(changes["notes.md"], ["+added line that starts with a plus"])  # Assert
        self.assertEqual(changes["спец имя.rs"], ["let x = 1;"])

    def test_unquotes_octal_escaped_paths(self) -> None:
        # git quotes non-ASCII paths as octal UTF-8 byte escapes.
        diff = '+++ "b/\\320\\261\\320\\260\\320\\267\\320\\260.rs"\n@@ -0,0 +1 @@\n+let x = 1;\n'
        changes = parse_diff(diff)
        self.assertEqual(changes["база.rs"], ["let x = 1;"])

    def test_unquotes_control_character_escapes(self) -> None:
        diff = '+++ "b/na\\fme.txt"\n@@ -0,0 +1 @@\n+hello\n'
        changes = parse_diff(diff)
        self.assertEqual(changes["na\fme.txt"], ["hello"])


class ShippedConfigsTest(unittest.TestCase):
    """Drift guard: shipped hook matchers must only name tools the gate knows."""

    def test_matcher_names_are_recognized_by_the_gate(self) -> None:
        recognized = gate.SHELL_TOOLS | gate.WRITE_TOOLS
        extractors = {
            ".zcode/config.json": lambda data: data["hooks"]["events"]["PreToolUse"],
            ".claude/settings.json": lambda data: data["hooks"]["PreToolUse"],
            ".codex/hooks.json": lambda data: data["hooks"]["PreToolUse"],
        }
        for relpath, extract in extractors.items():
            data = json.loads((PROJECT_ROOT / relpath).read_text(encoding="utf-8"))
            for entry in extract(data):
                for name in entry["matcher"].split("|"):
                    with self.subTest(config=relpath, name=name):
                        self.assertIn(name.strip(), recognized)

    def test_covered_write_tools_subset_of_the_gate_set(self) -> None:
        # write_guard's fail-closed set must not drift from gate.WRITE_TOOLS.
        self.assertLessEqual(_COVERED_TOOLS, gate.WRITE_TOOLS)


if __name__ == "__main__":
    unittest.main()
