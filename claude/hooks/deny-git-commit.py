#!/usr/bin/env python3
"""PreToolUse hook: keep Claude's commits, tags, pushes and PRs to allow-listed repos.

githooks/claude-guard enforces this for commits and pushes from inside git, however
the command is spelled. This hook covers what git cannot see (gh, glab, tags, and
switching the git hooks off) and gives an early, clear refusal for the rest.

It reads command text, so it is a guard rail, not a security boundary.

Exit 0 allows the command; exit 2 blocks it and shows stderr to Claude.
"""

import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys
from urllib.parse import unquote

# One host/owner/repo pattern per line, matched against the URL of origin.
ALLOWLIST = os.path.join(os.path.dirname(os.path.realpath(__file__)), "allowed-repos")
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
GITLAB_API_GUARDED = re.compile(r"^(merge_requests|merge_requests/\d+/merge|repository/.+|releases.*)$")
GITLAB_API_PROTECTION = re.compile(r"^protected_(branches|tags)")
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


def url_allowed(url):
    """Whether a scp-like, ssh or https URL, or host/owner/repo, is allow-listed."""
    key, found = re.subn(r"^[a-z+]+://([^@/]*@)?([^/:]+)(:\d+)?/+", r"\2/", url.casefold())
    if not found:
        key = re.sub(r"^([^@/]*@)?([^/:]+):/*", r"\2/", key)
    key = key.rstrip("/").removesuffix(".git")
    with open(ALLOWLIST) as f:
        patterns = [line.strip() for line in f if line.strip()]
    return ".." not in key and any(fnmatch.fnmatchcase(key, p) for p in patterns)


def git_output(path, *args):
    out = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, timeout=5)
    return out.stdout.strip() if out.returncode == 0 else ""


def path_allowed(path):
    """Whether path is in an allow-listed or throwaway repo; worktrees count as their repo."""
    common = git_output(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not common:
        return False
    if normalise(os.path.dirname(common.rstrip("/"))).startswith(TEMP_DIRS):
        return True
    return url_allowed(git_output(path, "config", "--get", "remote.origin.url"))


def slug_allowed(slug, host="github.com"):
    """Like url_allowed, for the owner/repo form that gh and glab also take."""
    return url_allowed(slug if ":" in slug or slug.count("/") > 1 else f"{host}/{slug}")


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
    if sub == "push" and any("merge_request." in a for a in rest):
        # In a fork, this may go to the upstream project.
        return "merge request options in git push, use glab mr create -R chbarnes/<repo>"
    if sub not in GIT_GUARDED:
        return None
    if sub == "tag" and (not rest or TAG_LIST_FLAGS & set(rest)):
        return None
    if redirected or not path_allowed(directory):
        return f"git {sub} in {directory}"
    return None


def check_gitlab_api(args, cwd):
    if api_method(args) == "GET":
        return None
    if any(a.strip("/") == "graphql" for a in args):
        found = re.search(r"mergeRequest(Create|Accept)|commitCreate|createBranch|branchRule", " ".join(args))
        return "glab api graphql mutation" if found else None
    for arg in args:
        match = re.match(r"(?:https://[^/]+/api/v4)?/?projects/([^/]+)/([^?]*)", arg)
        if not match:
            continue
        project, path = unquote(match[1]), match[2].rstrip("/")
        if GITLAB_API_PROTECTION.search(path):
            return f"glab api {path}"
        # A numeric project id can't be checked without asking GitLab.
        if project in (":id", ":fullpath"):
            ok = path_allowed(cwd)
        else:
            ok = "/" in project and slug_allowed(project, "gitlab.cern.ch")
        if GITLAB_API_GUARDED.search(path) and not ok:
            return f"glab api {path} on project {project}"
    return None


def api_method(args):
    method = option(args, "-X", "--method")
    if method is None:
        sends_body = any(option(args, n) is not None for n in ("-f", "-F", "--field", "--raw-field", "--input"))
        method = "POST" if sends_body else "GET"
    return method.upper()


def check_api(args):
    text = " ".join(args)
    if any(a.strip("/") == "graphql" for a in args):
        return "gh api graphql mutation" if GRAPHQL_GUARDED.search(text) else None
    method = api_method(args)
    if method == "GET":
        return None
    for arg in args:
        match = re.match(r"(?:https://api\.github\.com)?/?repos/([^/]+/[^/]+)(/[^?]*)?", arg)
        if not match:
            continue
        slug, path = match[1], (match[2] or "").rstrip("/")
        if API_PROTECTION.search(path):
            return f"gh api {method} {path}"
        if API_GUARDED.search(path) and not slug_allowed(slug):
            return f"gh api {method} on {slug}"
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
        return check_api(args) if program == "gh" else check_gitlab_api(args, cwd)
    if len(words) < 2 or words[1] not in FORGE_GUARDED[program].get(words[0], ()):
        return None
    call = f"{program} {words[0]} {words[1]}"
    if repo is not None:
        host = "github.com" if program == "gh" else "gitlab.cern.ch"
        return None if slug_allowed(repo, host) else f"{call} on {repo}"
    if program == "glab" and words[0] == "mr":
        # In a fork, glab may pick the upstream project.
        return f"{call} without -R chbarnes/<repo>"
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
