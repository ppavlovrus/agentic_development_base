"""Conventional Commits validation: git-hook mode and ``--range`` mode for CI.

The subject is exactly one line of ``type(scope): description``; an optional
body after a blank line is allowed, wrapped at 72 characters. Messages Git
itself generates (merge commits, fixups, reverts) are always accepted.
"""

import re
import subprocess
import sys
from pathlib import Path

TYPES = ("feat", "fix", "docs", "style", "refactor", "perf", "test", "build", "ci", "chore", "revert")
SUBJECT = re.compile(r"(?:%s)(?:\([^()\r\n]+\))?!?: \S[^\r\n]*" % "|".join(TYPES))
GENERATED = re.compile(r'(?:Merge .+|(?:fixup!|squash!|amend!) .+|Revert ".+")')
COMMIT_RULE = (
    "Commit message: one line 'type(scope): description' or 'type: description' "
    "('!' before the colon marks a breaking change); an optional body after a "
    "blank line is allowed, wrapped at 72. Types: " + ", ".join(TYPES) + ". "
    'Example: git commit -m "fix(api): return 429 when the limit is exceeded".'
)


def is_valid_subject(message: str) -> bool:
    """True for a conventional subject (Git-generated allowed) with an optional
    body whose lines stay within 72 characters."""
    text = message.rstrip("\r\n")
    first_line = text.split("\n", 1)[0].rstrip("\r")
    if not (SUBJECT.fullmatch(first_line) or GENERATED.fullmatch(first_line)):
        return False
    body = text.split("\n", 1)[1] if "\n" in text else ""
    return all(line == "" or len(line) <= 72 for line in body.split("\n"))


def message_from_file(path: str) -> str:
    """Read a commit message file, dropping comment lines and trailing blanks."""
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    kept = [line for line in lines if not line.startswith("#")]
    while kept and not kept[-1].strip():
        kept.pop()
    return "\n".join(kept)


def commits_in_range(revision_range: str) -> list[tuple[str, str]]:
    """Return ``(short-sha, message)`` pairs for commits inside the range."""
    output = subprocess.run(
        ["git", "log", "--no-merges", "--format=%H%x1f%B%x1e", revision_range],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    commits: list[tuple[str, str]] = []
    for record in output.split("\x1e"):
        if record.strip():
            sha, body = record.strip("\n").split("\x1f", 1)
            commits.append((sha[:12], body.strip()))
    return commits


def main(argv: list[str]) -> int:
    """Entry point: hook mode (message file) or range mode for CI."""
    if len(argv) == 3 and argv[1] == "--range":
        bad = [(sha, body) for sha, body in commits_in_range(argv[2]) if not is_valid_subject(body)]
        for sha, body in bad:
            first = body.splitlines()[0] if body else "(empty)"
            print(f"{sha}: {first}", file=sys.stderr)
        if bad:
            print(COMMIT_RULE, file=sys.stderr)
        return 1 if bad else 0
    if len(argv) == 2:
        if is_valid_subject(message_from_file(argv[1])):
            return 0
        print(COMMIT_RULE, file=sys.stderr)
        return 1
    print("usage: commit_message.py <message-file> | --range <base>..<head>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
