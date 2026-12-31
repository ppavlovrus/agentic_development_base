"""Fail when the clippy lint table drifts between the skill and the templates.

The table lives in three places that must say the same thing: the ```toml
block of the skill's "Lint table" section (reference.md) and the Cargo.toml
of every template, a single crate's ``[lints]`` or a workspace's
``[workspace.lints]``. The ``clippy.toml`` settings are quoted in the same
section's prose and compared with each template's ``clippy.toml``.

Comparison is semantic (parsed TOML): the manifests carry per-lint comments
the skill does not.

    python3 harness/check_lints.py   # exit 1 on drift, one line per difference
"""

from __future__ import annotations

import sys

if sys.version_info < (3, 11):
    sys.exit("check_lints.py needs Python 3.11 or newer (tomllib)")

import re  # noqa: E402
import tomllib  # noqa: E402
from pathlib import Path  # noqa: E402

from sync import REPO_ROOT, template_dirs  # noqa: E402

SKILL_REFERENCE = Path("skills/rust-development/reference.md")
GROUPS = {"rust", "clippy"}

_TOML_BLOCK = re.compile(r"```toml\n(.*?)\n```", re.DOTALL)
_SETTING = re.compile(r"`([a-z0-9-]+ = [^`]+)`")


def _lint_section(text: str) -> str:
    """Text from the "Lint table" heading up to the next heading."""
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if line.startswith("### Lint table")), None)
    if start is None:
        raise ValueError('no "### Lint table" section')
    end = next((index for index in range(start + 1, len(lines)) if re.match(r"#{2,6} ", lines[index])), len(lines))
    return "\n".join(lines[start + 1 : end])


def reference_lints(text: str) -> dict:
    """The lint table of the skill's "Lint table" section: ``{group: {lint: setting}}``.

    Raises:
        ValueError: when the section or its toml block is missing, or a group is.
    """
    match = _TOML_BLOCK.search(_lint_section(text))
    if not match:
        raise ValueError("no toml block in the Lint table section")
    table = tomllib.loads(match.group(1))["lints"]
    missing = GROUPS - table.keys()
    if missing:
        raise ValueError(f"lint table without the {sorted(missing)} group(s)")
    return table


def reference_clippy_settings(text: str) -> dict:
    """``key = value`` settings quoted in the paragraphs of the lint section that name clippy.toml.

    Raises:
        ValueError: when no such setting is quoted.
    """
    paragraphs = [part for part in _lint_section(text).split("\n\n") if "`clippy.toml`" in part]
    settings = tomllib.loads("\n".join(found for part in paragraphs for found in _SETTING.findall(part)))
    if not settings:
        raise ValueError("no `key = value` setting is quoted next to clippy.toml")
    return settings


def manifest_lints(manifest: dict) -> dict:
    """The lint table of a parsed Cargo.toml: ``[lints]`` for a crate, ``[workspace.lints]`` for a workspace.

    Raises:
        ValueError: when the manifest has no table of its own (``[lints]
            workspace = true`` only points at one).
    """
    for table in (manifest.get("lints"), manifest.get("workspace", {}).get("lints")):
        if isinstance(table, dict) and GROUPS.intersection(table):
            return table
    raise ValueError("no [lints] or [workspace.lints] table in the manifest")


def _settings(table: dict) -> dict[tuple[str, str], object]:
    return {(group, lint): setting for group, lints in table.items() for lint, setting in lints.items()}


def lint_differences(expected: dict, actual: dict) -> list[str]:
    """One line per lint whose setting differs, in the same shape as ``table``; empty when they agree."""
    wanted, got = _settings(expected), _settings(actual)
    problems = [f"{'.'.join(key)}: missing" for key in sorted(wanted.keys() - got.keys())]
    problems += [f"{'.'.join(key)}: not in the skill" for key in sorted(got.keys() - wanted.keys())]
    problems += [
        f"{'.'.join(key)}: {got[key]!r} in the template, {wanted[key]!r} in the skill"
        for key in sorted(wanted.keys() & got.keys())
        if got[key] != wanted[key]
    ]
    return problems


def lint_drift(repo: Path) -> list[str]:
    """Differences between the skill's lint table and every template's; empty when they all agree."""
    text = (repo / SKILL_REFERENCE).read_text(encoding="utf-8")
    reference, settings = reference_lints(text), reference_clippy_settings(text)
    problems = []
    for template in template_dirs(repo):
        name = template.relative_to(repo).as_posix()
        manifest = tomllib.loads((template / "Cargo.toml").read_text(encoding="utf-8"))
        problems += [f"{name}: {problem}" for problem in lint_differences(reference, manifest_lints(manifest))]
        clippy = tomllib.loads((template / "clippy.toml").read_text(encoding="utf-8"))
        problems += [
            f"{name}/clippy.toml: {problem}"
            for problem in lint_differences({"clippy": settings}, {"clippy": clippy})
        ]
    return problems


def main(repo: Path | None = None) -> int:
    """Exit 0 when every template agrees with the skill, 1 on drift, 2 when there is no template."""
    repo = repo or REPO_ROOT
    templates = template_dirs(repo)
    if not templates:
        print(f"no templates/ directory in {repo}", file=sys.stderr)
        return 2
    problems = lint_drift(repo)
    for problem in problems:
        print(problem)
    print(f"lint tables checked: {len(templates)}, drift: {len(problems)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
