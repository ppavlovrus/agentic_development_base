"""Guards for git commands issued by agents: commit hygiene and push safety.

Commands are tokenized with shlex and split on shell separators, so compound
lines like ``cargo fmt && git commit -am "fix: x"`` are checked per segment.
Clustered short flags (``-am``), attached values (``-mfoo``, ``--message=x``)
and refspec force-pushes (``+main:main``) are all understood.
"""

import re
import shlex
import subprocess
from collections.abc import Iterator
from pathlib import Path

from commit_message import COMMIT_RULE, is_valid_subject

PROTECTED_BRANCHES = {"main", "master"}
_SEPARATORS = ";|&()\n"
_GLOBAL_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
_GLOBAL_LONG_OPTS_WITH_VALUE = {"--git-dir", "--work-tree", "--namespace"}

NO_VERIFY_HINT = (
    "Git checks cannot be bypassed: --no-verify/-n is forbidden. Do this instead: fix the "
    "commit message so it passes the check, then run the command without these flags."
)
FORCE_PUSH_HINT = (
    "Force push rewrites others' history. Do this instead: git push --force-with-lease, "
    "and only to your own branch."
)
PROTECTED_BRANCH_HINT = (
    "Direct pushes to main/master are forbidden. Do this instead: push your feature branch "
    "and open a pull request."
)
EXPLICIT_MESSAGE_HINT = (
    "The commit message must be visible to checks: use exactly one -m \"...\" — no heredoc, "
    "no -F, no second -m. " + COMMIT_RULE
)
HOOKS_PATH_HINT = (
    "core.hooksPath is configured once by a human (see justfile / README). Do this instead: "
    "run a regular git command without changing hooksPath."
)


def _segments(command: str) -> list[list[str]]:
    """Split a shell line into token segments on ; && || | & and newlines."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|\n()")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    segments: list[list[str]] = []
    current: list[str] = []
    for token in lexer:
        if _is_separator_token(token):
            if current:
                segments.append(current)
                current = []
        else:
            current.append(token)
    if current:
        segments.append(current)
    return segments


def _is_separator_token(token: str) -> bool:
    return bool(token) and all(char in _SEPARATORS for char in token)


def _split_short_cluster(flags: str, value_letters: set[str]) -> tuple[set[str], str, str]:
    """Split a short-flag cluster into boolean flags, a value flag and its attached value.

    ``-am "x"`` -> ``({"a"}, "m", "")``; ``-mfix: x`` -> ``(set(), "m", "fix: x")``.
    Letters after a value-taking flag belong to its value, never to the flags.
    """
    booleans: set[str] = set()
    for position, letter in enumerate(flags):
        if letter in value_letters:
            return booleans, letter, flags[position + 1 :]
        booleans.add(letter)
    return booleans, "", ""


def _git_calls(tokens: list[str]) -> Iterator[tuple[list[str], str, list[str]]]:
    """Yield ``(global_options, subcommand, arguments)`` for each git invocation."""
    for index, token in enumerate(tokens):
        if re.split(r"[\\/]", token)[-1].casefold() != "git":
            continue
        cursor = index + 1
        global_options: list[str] = []
        while cursor < len(tokens) and tokens[cursor].startswith("-") and tokens[cursor] != "--":
            option = tokens[cursor]
            global_options.append(option)
            takes_next_value = (option in _GLOBAL_OPTS_WITH_VALUE and not option.startswith("--")) or (
                option in _GLOBAL_LONG_OPTS_WITH_VALUE and "=" not in option
            )
            if takes_next_value and cursor + 1 < len(tokens):
                global_options.append(tokens[cursor + 1])
                cursor += 1
            cursor += 1
        if cursor < len(tokens):
            yield global_options, tokens[cursor], tokens[cursor + 1 :]


def _current_branch(cwd: str) -> str:
    """Best-effort current branch name; empty when git cannot answer quickly."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _commit_problems(arguments: list[str]) -> list[str]:
    problems: list[str] = []
    messages: list[str] = []
    has_file_message = False
    generated = False
    amend = False
    no_edit = False
    index = 0
    while index < len(arguments):
        token = arguments[index]
        if token == "--":
            break
        if token.startswith("--"):
            name, eq, value = token.partition("=")
            if name == "--no-verify":
                problems.append(NO_VERIFY_HINT)
            elif name == "--message":
                messages.append(value if eq else (arguments[index + 1] if index + 1 < len(arguments) else ""))
                if not eq and index + 1 < len(arguments):
                    index += 1
            elif name == "--file":
                has_file_message = True
            elif name in {"--fixup", "--squash"}:
                generated = True
            elif name == "--amend":
                amend = True
            elif name == "--no-edit":
                no_edit = True
            index += 1
            continue
        if token.startswith("-") and len(token) > 1:
            booleans, value_flag, attached = _split_short_cluster(token[1:], {"m", "F"})
            if "n" in booleans:
                problems.append(NO_VERIFY_HINT)
            if value_flag == "F":
                has_file_message = True
            if value_flag == "m":
                if attached:
                    messages.append(attached)
                elif index + 1 < len(arguments):
                    messages.append(arguments[index + 1])
                    index += 1
            index += 1
            continue
        index += 1
    # `--amend --no-edit` keeps the previous (already checked) message;
    # a lone `--amend` opens an editor the harness cannot inspect.
    message_known = bool(messages) or generated or (amend and no_edit)
    if has_file_message or len(messages) > 1 or not message_known:
        problems.append(EXPLICIT_MESSAGE_HINT)
    elif messages and not is_valid_subject(messages[0]):
        problems.append(COMMIT_RULE)
    return problems


def _push_problems(arguments: list[str], cwd: str) -> list[str]:
    problems: list[str] = []
    positional: list[str] = []
    index = 0
    while index < len(arguments):
        token = arguments[index]
        if token == "--":
            break
        if token.startswith("--"):
            name = token.partition("=")[0]
            if name in {"--force", "--mirror", "--no-verify"}:
                problems.append(FORCE_PUSH_HINT if name != "--no-verify" else NO_VERIFY_HINT)
        elif token.startswith("-") and len(token) > 1:
            booleans, _, _ = _split_short_cluster(token[1:], {"o"})
            if "f" in booleans:
                problems.append(FORCE_PUSH_HINT)
            if "n" in booleans:
                problems.append(NO_VERIFY_HINT)
        else:
            positional.append(token)
        index += 1
    refspecs = positional[1:]
    if any(spec.startswith("+") for spec in refspecs):
        problems.append(FORCE_PUSH_HINT)
    if refspecs:
        targets: set[str] = set()
        for spec in refspecs:
            target = spec.lstrip("+").split(":")[-1].removeprefix("refs/heads/")
            if target == "HEAD":
                # `HEAD` resolves to the current branch at push time.
                target = _current_branch(cwd or str(Path.cwd()))
            targets.add(target)
    else:
        branch = _current_branch(cwd or str(Path.cwd()))
        # Without refspecs the current branch is pushed; --all pushes every branch.
        if "--all" in arguments or not {"--tags", "--mirror"} & set(arguments):
            targets = {branch} if branch else set()
        else:
            targets = set()
    if targets & PROTECTED_BRANCHES:
        problems.append(PROTECTED_BRANCH_HINT)
    return problems


def _hooks_path_touched(options_or_args: list[str]) -> bool:
    return any("core.hookspath" in str(option).casefold() for option in options_or_args)


def shell_problems(command: str, cwd: str) -> list[str]:
    """All harness violations found in one shell command line."""
    if "git" not in command.lower():
        return []
    problems: list[str] = []
    for tokens in _segments(command):
        for global_options, subcommand, arguments in _git_calls(tokens):
            if _hooks_path_touched(global_options):
                problems.append(HOOKS_PATH_HINT)
            if subcommand == "commit":
                problems.extend(_commit_problems(arguments))
            elif subcommand == "push":
                problems.extend(_push_problems(arguments, cwd))
            elif subcommand == "config" and _hooks_path_touched(arguments):
                positionals = [argument for argument in arguments if not argument.startswith("-")]
                # `git config core.hooksPath` (one positional) reads;
                # a second positional means the value is being written.
                if len(positionals) >= 2:
                    problems.append(HOOKS_PATH_HINT)
    return list(dict.fromkeys(problems))
