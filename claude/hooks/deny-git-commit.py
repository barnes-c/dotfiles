#!/usr/bin/env python3
"""PreToolUse hook: keep Claude's commits, tags, pushes and PRs to allow-listed repos.

githooks/claude-guard enforces this for commits and pushes from inside git, however
the command is spelled. This hook covers what git cannot see (gh, glab, tags, and
switching the git hooks off) and gives an early, clear refusal for the rest.

It reads command text, so it is a guard rail, not a security boundary.

Exit 0 allows the command; exit 2 blocks it and shows stderr to Claude.
"""

import json
import os
import re
import shlex
import subprocess
import sys

# One repo name per line: ~/Code/<name>, github.com/barnes-c/<name>.
ALLOWLIST = os.path.join(os.path.dirname(os.path.realpath(__file__)), "allowed-repos")
OWNER = "barnes-c"
TEMP_DIRS = ("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/")

GIT_GUARDED = {"commit", "tag", "push"}
FORGE_GUARDED = {
    "gh": {
        "pr": {"create", "new", "merge"},
        "release": {"create", "new", "edit", "delete", "upload", "delete-asset"},
    },
    "glab": {
        "mr": {"create", "new", "merge", "accept"},
        "release": {"create", "delete", "upload"},
    },
}
# API calls that do the same as the above, or that lift branch protection.
API_GUARDED = re.compile(r"/(pulls|pulls/\d+/merge|merges|git/.+|contents/.+|releases.*)$")
API_PROTECTION = re.compile(r"/(rulesets|branches/.+/protection)")
GRAPHQL_GUARDED = re.compile(
    r"(create|merge)PullRequest\b|AutoMerge|createCommitOnBranch|(create|update|delete)Refs?\b"
    r"|mergeBranch|RepositoryRuleset|BranchProtection"
)

SEPARATORS = ";&|()\n"
SHELLS = {"sh", "bash", "zsh", "dash"}
GIT_FLAGS_WITH_VALUE = {"-c", "--namespace", "--exec-path", "--super-prefix", "--config-env"}
TAG_LIST_FLAGS = {"-l", "--list"}
REDIRECTING_VARS = ("GIT_DIR=", "GIT_WORK_TREE=", "GIT_COMMON_DIR=", "GH_REPO=", "GH_HOST=")


def normalise(path):
    return os.path.realpath(os.path.expanduser(path)).casefold()


def allowed_names():
    with open(ALLOWLIST) as f:
        return {line.strip().casefold() for line in f if line.strip()}


def path_allowed(path):
    """Whether path is in an allow-listed or throwaway repo; worktrees count as their repo."""
    out = subprocess.run(
        ["git", "-C", path, "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True,
        text=True,
        timeout=5,
    )
    if out.returncode != 0:
        return False
    repo = normalise(os.path.dirname(out.stdout.strip().rstrip("/")))
    return repo.startswith(TEMP_DIRS) or repo in {
        normalise(f"~/Code/{name}") for name in allowed_names()
    }


def slug_allowed(slug):
    slug = re.sub(r"^(https://)?github\.com/", "", slug.casefold())
    owner, _, name = slug.partition("/")
    return owner == OWNER and name in allowed_names()


def tokenise(command):
    command = command.replace("\\\n", " ")
    lexer = shlex.shlex(command, posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        # Unbalanced quotes, e.g. an apostrophe in a heredoc: ignore quoting, so
        # that quoted text may be blocked but nothing gets through unchecked.
        return re.findall(rf"[{SEPARATORS}]+|[^\s{SEPARATORS}]+", re.sub(r"[\"'`]", " ", command))


def option(args, *names):
    """Value of the first of names in args, as `-R x`, `-Rx`, `--repo x` or `--repo=x`."""
    for i, arg in enumerate(args):
        for name in names:
            if arg == name:
                return args[i + 1] if i + 1 < len(args) else ""
            if name.startswith("--") and arg.startswith(name + "="):
                return arg[len(name) + 1 :]
            if not name.startswith("--") and arg.startswith(name):
                return arg[len(name) :]
    return None


def check_git(args, cwd, redirected):
    directory, i = cwd, 0
    while i < len(args) and args[i].startswith("-"):
        if args[i].casefold().startswith("--config-env=core.hookspath"):
            return "git with core.hooksPath overridden"
        if args[i] == "-C" and i + 1 < len(args):
            directory = os.path.join(directory, os.path.expanduser(args[i + 1]))
            i += 2
        elif args[i].startswith(("--git-dir", "--work-tree")):
            redirected = True
            i += 1 if "=" in args[i] else 2
        elif args[i] in GIT_FLAGS_WITH_VALUE:
            if i + 1 < len(args) and args[i + 1].casefold().startswith("core.hookspath"):
                return "git with core.hooksPath overridden"
            i += 2
        else:
            i += 1
    if i >= len(args):
        return None
    sub, rest = args[i], args[i + 1 :]

    if sub == "config":
        words = [a.casefold() for a in rest]
        if "core.hookspath" in words and (
            words[-1] != "core.hookspath" or any(w.startswith(("--unset", "unset")) for w in words)
        ):
            return "changing core.hooksPath"
    if sub == "push" and "--no-verify" in rest:
        return "git push --no-verify"
    if sub not in GIT_GUARDED:
        return None
    if sub == "tag" and (not rest or TAG_LIST_FLAGS & set(rest)):
        return None
    if redirected or not path_allowed(directory):
        return f"git {sub} in {directory}"
    return None


def check_api(args):
    text = " ".join(args)
    if any(a.strip("/") == "graphql" for a in args):
        return "gh api graphql mutation" if GRAPHQL_GUARDED.search(text) else None
    method = option(args, "-X", "--method")
    if method is None:
        sends_body = any(option(args, n) is not None for n in ("-f", "-F", "--field", "--raw-field", "--input"))
        method = "POST" if sends_body else "GET"
    if method.upper() == "GET":
        return None
    for arg in args:
        match = re.match(r"(?:https://api\.github\.com)?/?repos/([^/]+/[^/]+)(/[^?]*)?", arg)
        if not match:
            continue
        slug, path = match[1], (match[2] or "").rstrip("/")
        if API_PROTECTION.search(path):
            return f"gh api {method.upper()} {path}"
        if API_GUARDED.search(path) and not slug_allowed(slug):
            return f"gh api {method.upper()} on {slug}"
    return None


def check_forge(program, args, cwd, redirected):
    repo = option(args, "-R", "--repo")
    words, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg in ("-R", "--repo"):
            skip = True
        elif not arg.startswith("-"):
            words.append(arg)
    if not words:
        return None
    if words[0] == "api":
        return check_api(args) if program == "gh" else None
    if len(words) < 2 or words[1] not in FORGE_GUARDED[program].get(words[0], ()):
        return None
    call = f"{program} {words[0]} {words[1]}"
    if repo is not None:
        return None if program == "gh" and slug_allowed(repo) else f"{call} on {repo}"
    return f"{call} in {cwd}" if redirected or not path_allowed(cwd) else None


def check(command, cwd):
    """What to block in command, or None."""
    segments, stack, redirected = [[]], [], False
    for token in tokenise(command):
        if token and not token.strip(SEPARATORS):
            segments.extend([c] for c in token if c in "()")
            segments.append([])
        else:
            segments[-1].append(token)

    for segment in segments:
        if segment == ["("]:
            stack.append(cwd)
            continue
        if segment == [")"]:
            cwd = stack.pop() if stack else cwd
            continue

        for i, token in enumerate(segment):
            if token.startswith(REDIRECTING_VARS):
                redirected = True
            if re.match(r"(CLAUDECODE|GIT_CONFIG\w*)=|(-u|--unset=)CLAUDECODE$", token) or (
                token == "CLAUDECODE" and {"unset", "-u", "--unset"} & set(segment[:i])
            ):
                return "changing the variables the git hooks rely on"

            # Code inside a quoted string: sh -c '...', eval '...', "$(...)".
            nested = None
            if "eval" in segment[:i] or (
                i > 0
                and re.fullmatch(r"-[a-z]*c", segment[i - 1])
                and SHELLS & {t.rsplit("/", 1)[-1] for t in segment[:i]}
            ):
                nested = token
            elif "$(" in token or "`" in token:
                nested = re.split(r"\$\(|`", token, maxsplit=1)[1].replace("`", " ; ")
            if nested and (found := check(nested, cwd)):
                return found

            # Any position, so that wrappers and keywords (env, timeout, then) don't matter.
            program = token.lstrip("`").rsplit("/", 1)[-1]
            args = [a.rstrip("`") for a in segment[i + 1 :]]
            found = None
            if program == "git":
                found = check_git(args, cwd, redirected)
            elif program in FORGE_GUARDED:
                found = check_forge(program, args, cwd, redirected)
            if found:
                return found

        words = [t for t in segment if t not in ("{", "if", "then", "do", "else", "!")]
        if words and words[0] in ("cd", "pushd"):
            target = next((w for w in words[1:] if w != "--"), "~")
            cwd = os.path.join(cwd, os.path.expanduser(target))
        elif words and words[0] == "popd":
            cwd = os.path.join(cwd, "-")
    return None


def main():
    payload = json.load(sys.stdin)
    command = (payload.get("tool_input") or {}).get("command") or ""
    found = check(command, payload.get("cwd") or os.getcwd())
    if not found:
        return 0
    print(
        f"Blocked by ~/.claude/hooks/deny-git-commit.py: {found}. Claude may commit, tag, "
        "push and open or merge PRs only in the repos in claude/hooks/allowed-repos, and "
        "may not switch the guard off. Leave the work in the working tree and tell the "
        "user what is left for them to do.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"deny-git-commit.py failed, so the command is blocked: {e!r}", file=sys.stderr)
        sys.exit(2)
