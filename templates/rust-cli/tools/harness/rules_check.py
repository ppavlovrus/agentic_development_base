"""CI-side content check: rules applied to lines added since the base ref."""

import subprocess
import sys

from rules_engine import load_rules, violations

_ESCAPES = {"a": "\a", "b": "\b", "t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r", '"': '"', "\\": "\\"}


def _unquote(path: str) -> str:
    """Undo git's C-style path quoting (``"\\320\\261.rs"``, escaped spaces)."""
    if not (path.startswith('"') and path.endswith('"') and len(path) >= 2):
        return path
    body, out, index = path[1:-1], bytearray(), 0
    while index < len(body):
        char = body[index]
        if char == "\\" and index + 1 < len(body):
            nxt = body[index + 1]
            if nxt in _ESCAPES:
                out += _ESCAPES[nxt].encode("utf-8")
                index += 2
                continue
            octal = body[index + 1 : index + 4]
            if len(octal) == 3 and all(digit in "01234567" for digit in octal):
                out.append(int(octal, 8))
                index += 4
                continue
        out += char.encode("utf-8")
        index += 1
    return out.decode("utf-8", errors="replace")


def parse_diff(output: str) -> dict[str, list[str]]:
    """Map of path -> added lines parsed from ``git diff`` text.

    Added content is collected only inside hunks, so an added line that looks
    like a header (content starting with ``++``) is kept, and quoted paths
    (non-ASCII, spaces) are unquoted.
    """
    changes: dict[str, list[str]] = {}
    current: str | None = None
    in_hunk = False
    for line in output.splitlines():
        if line.startswith("diff --git "):
            current, in_hunk = None, False
        elif in_hunk and current is not None and line.startswith("+"):
            changes[current].append(line[1:])
        elif line.startswith("+++ "):
            named = _unquote(line[4:])
            if named.startswith("b/"):
                named = named[2:]
            if named != "/dev/null":
                current = named
                changes.setdefault(current, [])
            in_hunk = False
        elif line.startswith("@@"):
            in_hunk = True
    return changes


def added_lines_since(base: str) -> dict[str, list[str]]:
    """Map of path -> added lines for added/modified/renamed files since ``base``."""
    output = subprocess.run(
        [
            "git",
            "diff",
            "--unified=0",
            "--no-color",
            "--no-ext-diff",
            # A pure rename carries no +lines; --no-renames turns it into
            # delete+add so the file's full content is checked under its new
            # path (path-dependent rules must not be bypassed by renames).
            "--no-renames",
            "--diff-filter=AMR",
            f"{base}...HEAD",
        ],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    return parse_diff(output)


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
