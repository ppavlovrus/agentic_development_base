"""Guards for git commands issued by agents: commit hygiene and push safety.

Commands are tokenized with shlex and split on shell separators, so compound
lines like ``cargo fmt && git commit -am "fix: x"`` are checked per segment.
Clustered short flags (``-am``), attached values (``-mfoo``, ``--message=x``)
and refspec force-pushes (``+main:main``) are all understood. Only tokens in
command position count as git calls (``echo git push`` is not one), and the
push context follows ``cd`` and ``git -C`` so another repository's protected
branches are checked there.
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
_COMMAND_PREFIXES = {"env", "nice", "nohup", "exec", "command", "sudo", "time"}
# Wrapper flags that consume the next token as their value.
_WRAPPER_VALUE_FLAGS = {"sudo": {"u"}, "nice": {"n"}, "env": {"u"}}
_VARIABLE_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
# push.default values that push exactly the current branch (or nothing).
_UNAMBIGUOUS_PUSH_DEFAULTS = {"simple", "current", "upstream", "tracking", "nothing"}

NO_VERIFY_HINT = (
    "Git checks cannot be bypassed: --no-verify is forbidden (-n means the same on commit). "
    "Do this instead: fix the commit message so it passes the check, then run the command "
    "without these flags."
)
FORCE_PUSH_HINT = (
    "Force push rewrites others' history. Do this instead: git push --force-with-lease, "
    "and only to your own branch."
)
PROTECTED_BRANCH_HINT = (
    "Direct pushes to main/master are forbidden. Do this instead: push your feature branch "
    "and open a pull request."
)
EXPLICIT_DESTINATION_HINT = (
    "This push may update branches the check cannot see (--all, or a multi-branch "
    "push.default). Do this instead: git push <remote> <branch> with an explicit refspec, "
    "or keep push.default at 'simple'."
)
EXPLICIT_MESSAGE_HINT = (
    "The commit message must be visible to checks: use -m \"...\" (a second -m may carry "
    "the body) — no heredoc, no -F. " + COMMIT_RULE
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
    """Yield ``(global_options, subcommand, arguments)`` for each git invocation.

    ``git`` counts only in command position: the first token, after variable
    assignments, or after a wrapper (``env``, ``sudo``, ``nice``, …) together
    with the wrapper's own flags and values (``env -u VAR git``). ``git`` as
    an argument (``echo git push``, ``sudo grep git``) is not a call.
    """
    start, wrapper = 0, ""
    while start < len(tokens):
        token = tokens[start]
        if not wrapper:
            if token in _COMMAND_PREFIXES:
                wrapper = re.split(r"[\\/]", token)[-1].casefold()
                start += 1
                continue
            if _VARIABLE_ASSIGNMENT.match(token):
                start += 1
                continue
            break
        if re.split(r"[\\/]", token)[-1].casefold() == "git":
            break
        if _VARIABLE_ASSIGNMENT.match(token) or (token.startswith("-") and token != "--"):
            value_flags = _WRAPPER_VALUE_FLAGS.get(wrapper, set())
            flag = token.lstrip("-").partition("=")[0]
            if flag in value_flags and "=" not in token:
                start += 2  # the flag and its value (sudo -u user, nice -n 5)
                continue
            start += 1
            continue
        break  # another program: git is its argument, not the command
    if start >= len(tokens) or re.split(r"[\\/]", tokens[start])[-1].casefold() != "git":
        return
    cursor = start + 1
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


def _push_default(cwd: str) -> str:
    """Configured push.default; empty when unset or git cannot answer."""
    try:
        result = subprocess.run(
            ["git", "config", "--get", "push.default"],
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
    if has_file_message or not message_known:
        problems.append(EXPLICIT_MESSAGE_HINT)
    elif messages and not is_valid_subject(messages[0]):
        # A second -m may carry the body; the first one is the subject.
        problems.append(COMMIT_RULE)
    return problems


def _push_problems(arguments: list[str], cwd: str) -> list[str]:
    problems: list[str] = []
    positional: list[str] = []
    dry_run = False
    index = 0
    while index < len(arguments):
        token = arguments[index]
        if token == "--":
            break
        if token.startswith("--"):
            name = token.partition("=")[0]
            if name in {"--force", "--mirror", "--no-verify"}:
                problems.append(FORCE_PUSH_HINT if name != "--no-verify" else NO_VERIFY_HINT)
            elif name == "--dry-run":
                dry_run = True
        elif token.startswith("-") and len(token) > 1:
            booleans, _, _ = _split_short_cluster(token[1:], {"o"})
            if "f" in booleans:
                problems.append(FORCE_PUSH_HINT)
            if "n" in booleans:
                dry_run = True
        else:
            positional.append(token)
        index += 1
    if dry_run:
        # A dry run mutates nothing, so destination checks do not apply.
        return problems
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
        targets = set()
        if "--all" in arguments:
            # Every local branch is pushed; protected ones may ride along.
            problems.append(EXPLICIT_DESTINATION_HINT)
        else:
            mode = _push_default(cwd or str(Path.cwd()))
            # An unset or unreadable config falls back to git's default "simple".
            if mode and mode not in _UNAMBIGUOUS_PUSH_DEFAULTS:
                problems.append(EXPLICIT_DESTINATION_HINT)
            elif mode != "nothing":
                branch = _current_branch(cwd or str(Path.cwd()))
                targets = {branch} if branch else set()
    if targets & PROTECTED_BRANCHES:
        problems.append(PROTECTED_BRANCH_HINT)
    return problems


def _hooks_path_touched(options_or_args: list[str]) -> bool:
    return any("core.hookspath" in str(option).casefold() for option in options_or_args)


def _resolve_dir(target: str, base: str) -> str:
    """Resolve a `cd`/`-C` target against the current context directory."""
    path = Path(target).expanduser()
    return str(path) if path.is_absolute() else str((Path(base) / path).resolve())


def shell_problems(command: str, cwd: str) -> list[str]:
    """All harness violations found in one shell command line."""
    if "git" not in command.lower():
        return []
    problems: list[str] = []
    effective_cwd = cwd
    for tokens in _segments(command):
        if tokens and tokens[0] == "cd" and len(tokens) > 1:
            # A `cd` earlier in the line moves later git calls to that repo.
            effective_cwd = _resolve_dir(tokens[1], effective_cwd)
            continue
        for global_options, subcommand, arguments in _git_calls(tokens):
            git_cwd = effective_cwd
            if "-C" in global_options:
                # The collected options list pairs "-C" with its value.
                position = global_options.index("-C")
                if position + 1 < len(global_options):
                    git_cwd = _resolve_dir(global_options[position + 1], effective_cwd)
            if _hooks_path_touched(global_options):
                problems.append(HOOKS_PATH_HINT)
            if subcommand == "commit":
                problems.extend(_commit_problems(arguments))
            elif subcommand == "push":
                problems.extend(_push_problems(arguments, git_cwd))
            elif subcommand == "config" and _hooks_path_touched(arguments):
                positionals = [argument for argument in arguments if not argument.startswith("-")]
                # `git config core.hooksPath` (one positional) reads;
                # a second positional means the value is being written.
                if len(positionals) >= 2:
                    problems.append(HOOKS_PATH_HINT)
    return list(dict.fromkeys(problems))
