#!/usr/bin/env python3
"""PreToolUse hook: refuse git commit/tag/push and PR creation outside allow-listed repos.

Permission rules match on a command prefix, so they miss the forms that do not
start with "git commit" -- `git -c user.name=x commit`, `FOO=bar git commit`,
`cd repo && git commit`. This tokenises the command instead and inspects every
pipeline segment, so the position of the git call in the line does not matter.
It follows `cd` and `git -C` to find which repo each call targets.

Exit 0 allows the command; exit 2 blocks it and shows stderr to Claude.
"""

import json
import os
import re
import shlex
import subprocess
import sys

# Repos where Claude may commit, tag, push and open PRs. Worktrees of these count as the repo.
ALLOWED_REPOS = {
    "~/Code/blog",
    "~/Code/chep-2026",
    "~/Code/dashboard-as-code",
    "~/Code/dotfiles",
    "~/Code/homelab",
    "~/Code/homelab-issues",
    "~/Code/renovate-config",
    "~/Code/resume",
    "~/Code/thesis",
}

GUARDED = {"commit", "tag", "push"}

# Forge CLI calls that open a PR/MR.
PR_CREATE = {"gh": ["pr", "create"], "glab": ["mr", "create"]}

# Characters that separate commands when unquoted.
SEPARATORS = ";&|()\n"

# git's own global options, before the subcommand. Those in the first set
# consume the token after them, so the subcommand sits two places on.
FLAGS_WITH_VALUE = {
    "-c",
    "-C",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--exec-path",
    "--super-prefix",
}

# `git tag` with no arguments, or with these, only lists tags.
TAG_LIST_FLAGS = {"-l", "--list"}


def normalise(path):
    return os.path.realpath(os.path.expanduser(path)).casefold()


def repo_of(path):
    """The main repo for path, also when path is inside one of its worktrees."""
    try:
        out = subprocess.run(
            ["git", "-C", path, "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    return normalise(os.path.dirname(out.stdout.strip().rstrip("/")))


def split_segments(command):
    lexer = shlex.shlex(command, posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:
        # Unbalanced quotes (e.g. an apostrophe in a heredoc); split on every
        # separator, quoted or not, rather than let the command through unchecked.
        return [part.split() for part in re.split(f"[{SEPARATORS}]+", command)]

    segments = [[]]
    for token in tokens:
        if token and not token.strip(SEPARATORS):
            segments.append([])
        else:
            segments[-1].append(token)
    return segments


def blocked_calls(command, cwd):
    """Yield (call, directory) for each guarded call outside the allowlist."""
    allowed = {normalise(p) for p in ALLOWED_REPOS}

    for segment in split_segments(command):
        i = 0

        # Skip leading VAR=value environment assignments.
        while i < len(segment) and "=" in segment[i] and not segment[i].startswith("-"):
            i += 1
        if i >= len(segment):
            continue

        if segment[i] == "cd":
            target = segment[i + 1] if i + 1 < len(segment) else "~"
            cwd = os.path.join(cwd, os.path.expanduser(target))
            continue

        # Match on the program name, however it is spelled on disk.
        program = segment[i].rsplit("/", 1)[-1]
        if program in PR_CREATE:
            args = segment[i + 1 :]
            # -R/--repo targets a repo other than the one in cwd; don't follow it.
            elsewhere = any(a.startswith(("-R", "--repo")) for a in args)
            if args[:2] == PR_CREATE[program] and (elsewhere or repo_of(cwd) not in allowed):
                yield " ".join([program, *args[:2]]), cwd
            continue
        if program != "git":
            continue
        i += 1

        # Step over git's global options to reach the subcommand.
        directory, unresolvable = cwd, False
        while i < len(segment):
            token = segment[i]
            if token == "-C" and i + 1 < len(segment):
                directory = os.path.join(directory, os.path.expanduser(segment[i + 1]))
                i += 2
            elif token.startswith(("--git-dir", "--work-tree")):
                # These point git elsewhere; don't try to follow them.
                unresolvable = True
                i += 1 if "=" in token else 2
            elif token in FLAGS_WITH_VALUE:
                i += 2
            elif token.startswith("-"):
                i += 1
            else:
                break

        if i >= len(segment) or segment[i] not in GUARDED:
            continue
        args = segment[i + 1 :]
        if segment[i] == "tag" and (not args or TAG_LIST_FLAGS & set(args)):
            continue
        if unresolvable or repo_of(directory) not in allowed:
            yield f"git {segment[i]}", directory


def main():
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0

    command = (payload.get("tool_input") or {}).get("command") or ""
    cwd = payload.get("cwd") or os.getcwd()
    blocked = list(blocked_calls(command, cwd))
    if not blocked:
        return 0

    sub, directory = blocked[0]
    print(
        f"Blocked by ~/.claude/hooks/deny-git-commit.py: {sub} in {directory} is "
        "not in ALLOWED_REPOS. The user makes their own commits, tags, pushes and PRs there. Leave "
        "the work in the working tree and describe the suggested commit boundaries "
        "instead.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
