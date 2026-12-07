"""Rule registry and matching for the enforcement harness.

Rules live in ``rules.json`` next to this file. Only lines that an action
*adds* are checked, so pre-existing violations never block new work.
"""

import difflib
import functools
import json
import re
from fnmatch import fnmatchcase
from pathlib import Path

HARNESS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = HARNESS_DIR.parent.parent

_REQUIRED_FIELDS = {"id", "applies", "pattern", "rule", "fix"}


def load_rules(path: Path | None = None) -> list[dict]:
    """Load and validate the rule registry.

    Raises:
        ValueError: when a rule misses one of the required fields.
    """
    source = path or HARNESS_DIR / "rules.json"
    data = json.loads(source.read_text(encoding="utf-8"))
    rules: list[dict] = []
    for entry in data["rules"]:
        missing = _REQUIRED_FIELDS - entry.keys()
        if missing:
            raise ValueError(f"rule {entry.get('id', '?')}: missing fields {sorted(missing)}")
        rule = {**entry, "regex": re.compile(entry["pattern"])}
        rule.setdefault("excludes", [])
        rule.setdefault("excerpt", True)
        rules.append(rule)
    # Backwards compatibility: a registry may still carry a global excludes
    # level; it is merged into every rule.
    for pattern in data.get("excludes", []):
        for rule in rules:
            if pattern not in rule["excludes"]:
                rule["excludes"].append(pattern)
    return rules


@functools.lru_cache(maxsize=1)
def default_rules() -> tuple[dict, ...]:
    """Cached copy of the default registry (the hook runs on every tool call)."""
    return tuple(load_rules())


def _glob_matches(path: str, pattern: str) -> bool:
    """fnmatch-style match; `*` crosses `/`, and a `**/` prefix is optional."""
    return fnmatchcase(path, pattern) or (
        pattern.startswith("**/") and fnmatchcase(path, pattern[3:])
    )


def rule_applies(rule: dict, path: str) -> bool:
    """True when the path matches one of the rule's applies masks and none of its excludes."""
    return any(_glob_matches(path, pattern) for pattern in rule["applies"]) and not any(
        _glob_matches(path, pattern) for pattern in rule["excludes"]
    )


def added_lines(before: str, after: str) -> list[str]:
    """Lines present in ``after`` but absent from ``before`` (inserted or replaced)."""
    old, new = before.splitlines(), after.splitlines()
    added: list[str] = []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, _, _, start, end in matcher.get_opcodes():
        if tag in {"insert", "replace"}:
            added.extend(new[start:end])
    return added


def violations(rules: list[dict], path: str, lines: list[str]) -> list[str]:
    """Check added lines against the applicable rules.

    Returns one denial text per violated rule; every text says what to do
    instead, so an agent can fix its action on the first retry. Rules with
    ``"excerpt": false`` (secrets) never quote the matched line — repeating
    the secret into stderr or CI logs would republish it.
    """
    found: list[str] = []
    for rule in rules:
        if not rule_applies(rule, path):
            continue
        for number, line in enumerate(lines, start=1):
            if rule["regex"].search(line):
                location = f"File {path}, added line {number}"
                if rule.get("excerpt", True):
                    excerpt = line.strip()
                    if len(excerpt) > 80:
                        excerpt = excerpt[:77] + "..."
                    location += f": «{excerpt}»"
                found.append(
                    f"{rule['id']}: {rule['rule']}. Do this instead: {rule['fix']}. {location}"
                )
                break
    return found


def relative_path(path: Path, root: Path = PROJECT_ROOT) -> str | None:
    """Posix path relative to the project root, or None when the path is outside."""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None
