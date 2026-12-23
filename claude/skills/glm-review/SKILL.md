---
name: glm-review
description: Have GLM (via the CERN AI gateway) review code read-only, then verify each of its findings against the repo before reporting. Use when the user asks for a GLM review or a second-model review.
argument-hint: "[path or focus, e.g. manifests/infrastructure/gateway]"
---

# GLM review, Claude verifies

GLM proposes findings; you decide which are real. Never let GLM edit files.

## 1. Run GLM

Scope is `$ARGUMENTS`; if empty, review the uncommitted diff (`git diff`), or the whole repo if
the tree is clean. Run from the repo root, prompt on stdin (`--disallowedTools` is variadic and
swallows a trailing prompt argument):

```sh
cat <<'EOF' | \
ANTHROPIC_BASE_URL=https://aigw.cern.ch \
ANTHROPIC_AUTH_TOKEN=$(security find-generic-password -a "$USER" -s cern-aigw -w) \
CLAUDE_CONFIG_DIR="$TMPDIR/glm-claude" \
claude -p --model glm-5.3-flash-int4 --disallowedTools Bash Edit Write NotebookEdit 2>&1 \
  | grep -v -e "doesn't recognize the model" -e unrecognized_model
Review <SCOPE> for correctness and security problems. Read-only: do not edit files.
For each finding output:
- file:line
- the problem, and the concrete failure it causes
- the proposed fix
Only report problems you can point to in the code. No style nits.
EOF
```

- Declare `aigw.cern.ch` in `allowed_domains`; use a 600000 ms timeout.
- Never print or log the key.
- Available models: `curl -s https://aigw.cern.ch/v1/models -H "Authorization: Bearer <key>"`.

## 2. Verify every finding yourself

For each finding, read the code it cites. Don't trust GLM's description of it. Check:

- **Is the claim true?** Paths exist, values are what GLM says, the behaviour it describes is
  real (e.g. a namespaced CiliumNetworkPolicy's `{}` selector is already namespace-scoped).
- **Does the fix work, and what else does it touch?** Look for other consumers of anything the
  fix changes: routes in namespaces a new selector would exclude, IP lists that must track
  inventory, etc.
- **Is it a no-op?** A change that restates the default fixes nothing.

## 3. Report, don't apply

One entry per finding, grouped as: **real fix** / **real problem, wrong fix** (say what
breaks and what the right fix is) / **no-op** / **wrong**. Cite `file:line`. Say plainly which
findings GLM got wrong.

Edit only after the user picks which fixes to apply.
