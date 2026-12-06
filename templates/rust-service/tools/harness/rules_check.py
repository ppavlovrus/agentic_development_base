"""CI-side content check: rules applied to lines added since the base ref."""

import subprocess
import sys

from rules_engine import load_rules, violations


def added_lines_since(base: str) -> dict[str, list[str]]:
    """Map of path -> added lines for added/modified/renamed files since ``base``."""
    output = subprocess.run(
        [
            "git",
            "diff",
            "--unified=0",
            "--no-color",
            "--no-ext-diff",
            "--diff-filter=AMR",
            f"{base}...HEAD",
        ],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    changes: dict[str, list[str]] = {}
    current: str | None = None
    for line in output.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
            changes.setdefault(current, [])
        elif current and line.startswith("+") and not line.startswith("+++"):
            changes[current].append(line[1:])
    return changes


def main(argv: list[str]) -> int:
    """Entry point: exit 1 with one line per violation when new lines break rules."""
    if len(argv) != 3 or argv[1] != "--base":
        print("usage: rules_check.py --base <ref>", file=sys.stderr)
        return 2
    rules = load_rules()
    problems = [
        problem
        for path, lines in added_lines_since(argv[2]).items()
        for problem in violations(rules, path, lines)
    ]
    for problem in problems:
        print(problem, file=sys.stderr)
    print(f"rules: {len(rules)}, violations on new lines: {len(problems)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
