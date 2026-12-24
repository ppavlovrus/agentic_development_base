"""Content rules applied to the lines a write tool is about to add.

Dispatch is content-based so the same code serves Write, Edit, MultiEdit and
ApplyPatch regardless of how the host names the tool:

* an input with ``content`` and a file path is a full-file write (diffed
  against the file on disk);
* an input with ``old_string``/``new_string`` (or a list of ``edits``) is an
  incremental edit;
* an input whose ``command``/``input`` looks like an apply_patch payload is
  parsed per-file from the patch markers;
* anything else is an unknown format. For the tools this harness claims to
  check that means denial (fail closed: an unreadable payload is an
  unchecked write, not a clean one); tools out of scope pass through.
"""

from pathlib import Path

from rules_engine import PROJECT_ROOT, added_lines, default_rules, relative_path, violations

_PATCH_MARKERS = ("*** Add File: ", "*** Update File: ", "*** Move to: ")
_PATCH_END = ("*** Delete File: ", "*** End Patch")
_COVERED_TOOLS = {"Write", "Edit", "MultiEdit", "ApplyPatch", "apply_patch"}

UNSUPPORTED_PAYLOAD_HINT = (
    "write.unsupported-payload: the harness could not read this write payload, so it cannot "
    "check the lines about to be added. Do this instead: use the tool's standard fields — "
    "file_path + content for a full write, old_string/new_string (or edits) for an edit, "
    "or a proper apply_patch payload."
)


def _looks_like_patch(text: str) -> bool:
    return any(line.startswith(marker) for line in text.splitlines() for marker in _PATCH_MARKERS)


def _patch_changes(patch: str, cwd: str) -> dict[Path, list[str]]:
    """Map of path -> added (`+`) lines parsed from an apply_patch payload."""
    changes: dict[Path, list[str]] = {}
    current: Path | None = None
    for line in patch.splitlines():
        marker = next((m for m in _PATCH_MARKERS if line.startswith(m)), None)
        if marker:
            named = line[len(marker):].strip()
            candidate = Path(named)
            current = candidate if candidate.is_absolute() else Path(cwd) / named
            changes.setdefault(current, [])
        elif any(line.startswith(end) for end in _PATCH_END):
            current = None
        elif current is not None and line.startswith("+"):
            changes[current].append(line[1:])
    return changes


def _file_changes(tool_input: dict, cwd: str) -> dict[Path, list[str]] | None:
    """Added lines per path for one write action; None for unknown formats."""
    named = tool_input.get("file_path") or tool_input.get("path") or tool_input.get("fileName")
    if isinstance(named, str) and named:
        path = Path(named) if Path(named).is_absolute() else Path(cwd) / named
        if isinstance(tool_input.get("content"), str):
            before = path.read_text(encoding="utf-8-sig", errors="replace") if path.is_file() else ""
            return {path: added_lines(before, tool_input["content"])}
        if not any(key in tool_input for key in ("old_string", "new_string", "edits")):
            return None
        edits = tool_input.get("edits") if isinstance(tool_input.get("edits"), list) else [tool_input]
        lines: list[str] = []
        for edit in edits:
            if not isinstance(edit, dict) or not ({"old_string", "new_string"} & edit.keys()):
                return None
            lines.extend(added_lines(str(edit.get("old_string", "")), str(edit.get("new_string", ""))))
        return {path: lines}
    for key in ("command", "input", "patch"):
        value = tool_input.get(key)
        if isinstance(value, list) and value:
            value = value[-1] if isinstance(value[-1], str) else ""
        if isinstance(value, str) and _looks_like_patch(value):
            return _patch_changes(value, cwd)
    return None


def write_problems(tool: str, tool_input: dict, cwd: str, root: Path = PROJECT_ROOT) -> list[str]:
    """Check the added lines of one write action against the rule registry.

    An unreadable payload from a tool this harness covers is denied (fail
    closed); tools outside the covered set pass through.
    """
    changes = _file_changes(tool_input, cwd)
    if changes is None:
        return [UNSUPPORTED_PAYLOAD_HINT] if tool in _COVERED_TOOLS else []
    rules = list(default_rules())
    found: list[str] = []
    for path, lines in changes.items():
        name = relative_path(path, root)
        if name is not None:
            found.extend(violations(rules, name, lines))
    return found
