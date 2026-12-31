"""Copy the enforcement harness from this directory into the templates and into projects.

The harness ships in two pieces: the engine under ``tools/harness/`` and the
host hook configs at the project root (their sources live under ``hosts/``).
Edit them here, never in a copy, then run:

    python3 harness/sync.py                     # update every template
    python3 harness/sync.py --target <project>  # update a project created from a template
    python3 harness/sync.py --check             # report drift, write nothing, exit 1 on drift

Exit code 2 means there was nothing to sync: no templates here, or a target
directory that does not exist.

A project keeps its own ``tools/harness/rules.local.json`` and
``tests/test_local_rules.py``: sync never touches them.
"""

from __future__ import annotations

import sys

if sys.version_info < (3, 10):
    sys.exit("sync.py needs Python 3.10 or newer, the same as the harness engine")

import argparse  # noqa: E402
import shutil  # noqa: E402
import stat  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import NamedTuple  # noqa: E402

HARNESS_DIR = Path(__file__).resolve().parent
REPO_ROOT = HARNESS_DIR.parent

ENGINE_FILES = (
    "commit_message.py",
    "gate",
    "gate.py",
    "rules_check.py",
    "rules_engine.py",
    "rules.json",
    "shell_guard.py",
    "write_guard.py",
    "tests/test_harness.py",
)
HOST_CONFIGS = (".githooks/commit-msg", ".zcode/config.json", ".claude/settings.json", ".codex/hooks.json")
SHIPPED_DIR = "tools/harness"
# A project's own additions next to the shipped files: sync leaves them alone.
TARGET_OWNED = ("rules.local.json", "tests/test_local_rules.py")
IGNORED_DIRS = {"__pycache__"}


class Change(NamedTuple):
    """One file in the target that differs from its source; ``source`` None means remove."""

    path: Path
    source: Path | None
    reason: str


def template_dirs(repo: Path) -> list[Path]:
    """Every template directory of the harness repository, in name order; empty when there is none."""
    templates = repo / "templates"
    if not templates.is_dir():
        return []
    return sorted(path for path in templates.iterdir() if path.is_dir())


def _executable(path: Path) -> bool:
    return bool(path.stat().st_mode & stat.S_IXUSR)


def _why_differs(source: Path, target: Path) -> str | None:
    """Why the target is not the source's copy; None when it is."""
    if not target.is_file():
        return "create"
    if source.read_bytes() != target.read_bytes():
        return "update"
    if _executable(source) != _executable(target):
        return "set executable" if _executable(source) else "clear executable"
    return None


def stale_files(target: Path) -> list[Path]:
    """Files under the target's harness directory that sync does not ship."""
    root = target / SHIPPED_DIR
    if not root.is_dir():
        return []
    kept = {target / SHIPPED_DIR / rel for rel in (*ENGINE_FILES, *TARGET_OWNED)}
    return sorted(
        path
        for path in root.rglob("*")
        if path.is_file()
        and path not in kept
        and not IGNORED_DIRS.intersection(path.relative_to(root).parts)
    )


def differences(source: Path, target: Path) -> list[Change]:
    """What sync would change in the target; empty when the target is in sync.

    ``source`` is the harness directory of this repository, ``target`` a
    project root.
    """
    pairs = [(source / rel, target / SHIPPED_DIR / rel) for rel in ENGINE_FILES]
    pairs += [(source / "hosts" / rel, target / rel) for rel in HOST_CONFIGS]
    changes = [Change(copy, origin, reason) for origin, copy in pairs if (reason := _why_differs(origin, copy))]
    changes += [Change(path, None, "stale, remove") for path in stale_files(target)]
    return changes


def apply(changes: list[Change]) -> None:
    """Carry out a plan from ``differences`` (copy2 keeps the executable bit)."""
    for change in changes:
        if change.source is None:
            change.path.unlink()
        else:
            change.path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(change.source, change.path)


def main(argv: list[str] | None = None) -> int:
    """Exit 0 when everything is in sync (or was just synced), 1 on drift, 2 when there is nothing to sync."""
    parser = argparse.ArgumentParser(description="Copy the enforcement harness into templates and projects.")
    parser.add_argument("--check", action="store_true", help="report drift, write nothing, exit 1 on drift")
    parser.add_argument(
        "--target", type=Path, action="append", default=[], metavar="PROJECT",
        help="a project created from a template (repeatable); default: every template",
    )
    args = parser.parse_args(argv)

    targets = [path.expanduser() for path in args.target] or template_dirs(REPO_ROOT)
    if not targets:
        print("no templates/ directory here; pass --target <project>", file=sys.stderr)
        return 2
    drift, usage_error = False, False
    for target in targets:
        # Templates are plain directories inside this repository; a target that
        # does not exist is a typo, not a project to fill.
        if not target.is_dir():
            print(f"{target}: not a directory, nothing synced", file=sys.stderr)
            usage_error = True
            continue
        changes = differences(HARNESS_DIR, target)
        for change in changes:
            print(f"{change.path}: {change.reason}")
        if not changes:
            print(f"{target}: up to date")
        elif args.check:
            print(f"{target}: {len(changes)} file(s) differ")
            drift = True
        else:
            apply(changes)
            print(f"{target}: updated {len(changes)} file(s)")
    return 2 if usage_error else 1 if drift else 0


if __name__ == "__main__":
    sys.exit(main())
