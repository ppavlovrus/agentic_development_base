"""PreToolUse gate: read the hook payload, deny forbidden actions with a fix hint.

Contract (ZCode / Claude Code / Codex): the payload arrives as JSON on stdin;
exit code 0 allows the action, exit code 2 blocks it with the reason printed
to stderr. Any internal failure blocks too (fail closed): a broken harness
must never become an open door.

Extra modes so every entry point shares one interpreter-probing wrapper
(``gate`` next to this file): ``--commit-msg <file>`` validates a commit
message (git hook), ``--selftest`` runs the harness unit tests.
"""

import json
import sys
import unittest
from pathlib import Path

HARNESS_DIR = Path(__file__).resolve().parent

SHELL_TOOLS = {"Bash", "PowerShell", "exec_command", "shell", "local_shell"}
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "ApplyPatch", "apply_patch", "NotebookEdit"}


def _command_text(tool_input: object) -> str:
    """Extract the command string from a shell tool input."""
    if isinstance(tool_input, str):
        return tool_input
    if not isinstance(tool_input, dict):
        return ""
    for key in ("command", "cmd", "input"):
        value = tool_input.get(key)
        if isinstance(value, str):
            return value
        if isinstance(value, list) and value:
            if len(value) >= 3 and value[1] in {"-c", "-lc", "-Command"}:
                return str(value[2])
            return " ".join(str(part) for part in value)
    return ""


def find_problems(payload: dict) -> list[str]:
    """Violations for one PreToolUse payload; empty list means the action is allowed."""
    # The guards load here, not at module level: a broken one must fail inside
    # main's fail-closed boundary. gate.py also runs without the wrapper
    # (Codex on Windows), and there a crash on import would exit 1 while the
    # host blocks only on 2.
    from shell_guard import shell_problems
    from write_guard import write_problems

    if payload.get("hook_event_name", "PreToolUse") != "PreToolUse":
        return []
    tool = str(payload.get("tool_name", ""))
    tool_input = payload.get("tool_input") or {}
    cwd = payload.get("cwd") or str(Path.cwd())
    if tool in SHELL_TOOLS:
        return shell_problems(_command_text(tool_input), cwd)
    if tool in WRITE_TOOLS:
        return write_problems(tool, tool_input if isinstance(tool_input, dict) else {}, cwd)
    return []


def _selftest() -> int:
    """Run the harness unit tests; 0 when they all pass."""
    suite = unittest.TestLoader().discover(str(HARNESS_DIR / "tests"))
    return 0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "--commit-msg":
        from commit_message import main as commit_message_main

        return commit_message_main(argv[1:])
    if len(argv) == 2 and argv[1] == "--selftest":
        return _selftest()
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        problems = find_problems(payload)
    except Exception as error:  # noqa: BLE001 - fail closed on any internal error
        print(
            f"Enforcement harness could not evaluate the action: {error}. Do this instead: "
            "pick an action the harness can check, or show this error to a human.",
            file=sys.stderr,
        )
        return 2
    if problems:
        print("\n\n".join(problems), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
