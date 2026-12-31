"""Rule registry and matching for the enforcement harness.

Rules live in ``rules.json`` next to this file, plus an optional
``rules.local.json``: the project's own overlay, which is never shipped or
synced. Only lines that an action *adds* are checked, so pre-existing
violations never block new work.
"""

import difflib
import functools
import json
import re
from fnmatch import fnmatchcase
from pathlib import Path

HARNESS_DIR = Path(__file__).resolve().parent
# The same files ship in two layouts: `<project>/tools/harness/` (the
# templates and the projects created from them) and `<repo>/harness/` (the
# harness repository, where the tests and the root CI run the engine in place).
SHIPPED = HARNESS_DIR.parent.name == "tools"
PROJECT_ROOT = HARNESS_DIR.parent.parent if SHIPPED else HARNESS_DIR.parent

LOCAL_RULES = "rules.local.json"
_REQUIRED_FIELDS = {"id", "applies", "pattern", "rule", "fix"}


def read_rules(source: Path) -> list[dict]:
    """Read, validate and compile one registry file.

    Raises:
        ValueError: when the file has no rules list or a rule misses one of
            the required fields.
    """
    data = json.loads(source.read_text(encoding="utf-8"))
    entries = data.get("rules")
    if not isinstance(entries, list):
        raise ValueError(f"{source.name}: no rules list")
    rules: list[dict] = []
    for entry in entries:
        missing = _REQUIRED_FIELDS - entry.keys()
        if missing:
            raise ValueError(f"{source.name}: rule {entry.get('id', '?')}: missing fields {sorted(missing)}")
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


def merge_rules(base: list[dict], overlay: list[dict]) -> list[dict]:
    """Concatenate two registries: the overlay's rules are checked after the base's.

    Raises:
        ValueError: when a rule id occurs more than once (a project must not
            silently override a shared rule).
    """
    merged = [*base, *overlay]
    seen: set[str] = set()
    for rule in merged:
        if rule["id"] in seen:
            raise ValueError(f"duplicate rule id: {rule['id']}")
        seen.add(rule["id"])
    return merged


def load_rules(path: Path | None = None) -> list[dict]:
    """Load the registry: ``rules.json`` plus ``rules.local.json`` when one sits beside it.

    Raises:
        ValueError: when a rule misses a required field or an id is duplicated.
    """
    source = path or HARNESS_DIR / "rules.json"
    local = source.with_name(LOCAL_RULES)
    overlay = read_rules(local) if local.is_file() else []
    return merge_rules(read_rules(source), overlay)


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
