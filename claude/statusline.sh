#!/usr/bin/env bash
# Claude Code status line: model, git branch, context + session usage bars.
input=$(cat)

MODEL=$(jq -r '.model.display_name // "?"' <<<"$input")
DIR=$(jq -r '.workspace.current_dir // ""' <<<"$input")
CTX=$(jq -r '.context_window.used_percentage // 0' <<<"$input" | cut -d. -f1)
SESS=$(jq -r '.rate_limits.five_hour.used_percentage // empty' <<<"$input")
WEEK=$(jq -r '.rate_limits.seven_day.used_percentage // empty' <<<"$input")
RESET=$(jq -r '.rate_limits.five_hour.resets_at // empty' <<<"$input")
EFFORT=$(jq -r '.effort.level // empty' <<<"$input")
WORKTREE=$(jq -r '.workspace.git_worktree // .worktree.name // empty' <<<"$input")

CYAN=$'\033[36m'; GREEN=$'\033[32m'; YELLOW=$'\033[33m'; RED=$'\033[31m'
DIM=$'\033[2m'; OFF=$'\033[0m'

bar() { # $1 = percent (int) -> 10-char colored progress bar
  local pct=$1 width=10 filled empty color f e
  filled=$((pct * width / 100)); ((filled > width)) && filled=$width
  ((filled < 0)) && filled=0
  empty=$((width - filled))
  if   ((pct >= 90)); then color=$RED
  elif ((pct >= 70)); then color=$YELLOW
  else color=$GREEN; fi
  printf -v f "%${filled}s"; printf -v e "%${empty}s"
  printf '%s' "${color}${f// /█}${OFF}${DIM}${e// /░}${OFF}"
}

# Line 1: directory + git branch + worktree (Claude Code's own footer shows the PR/MR)
LINE1="${DIR##*/}"
if BRANCH=$(git -C "$DIR" branch --show-current 2>/dev/null) && [ -n "$BRANCH" ]; then
  LINE1="$LINE1 ⎇ $BRANCH"
fi
[ -n "$WORKTREE" ] && LINE1="$LINE1 ${DIM}(wt: $WORKTREE)${OFF}"

# Pipeline status of the branch's GitLab MR, which Claude Code's footer doesn't show.
# glab runs in the background and the result is cached, so the line never waits.
REMOTE=$(git -C "$DIR" remote get-url origin 2>/dev/null)
if [ -n "$BRANCH" ] && [[ $REMOTE == *gitlab.cern.ch* ]] && command -v glab >/dev/null; then
  PROJ=${REMOTE#*gitlab.cern.ch}; PROJ=${PROJ#:7999}; PROJ=${PROJ#[:/]}; PROJ=${PROJ%.git}
  CACHE_DIR="${TMPDIR:-/tmp}/claude-statusline-ci"; mkdir -p "$CACHE_DIR"
  CACHE="$CACHE_DIR/$(printf '%s' "$PROJ@$BRANCH" | shasum | cut -c1-16)"
  MTIME=$(stat -c %Y "$CACHE" 2>/dev/null || /usr/bin/stat -f %m "$CACHE" 2>/dev/null || echo 0)
  if (($(date +%s) - MTIME > 60)); then
    touch "$CACHE"
    (
      P=$(jq -rn --arg s "$PROJ" '$s|@uri'); B=$(jq -rn --arg s "$BRANCH" '$s|@uri')
      IID=$(glab api "projects/$P/merge_requests?source_branch=$B&state=opened&per_page=1" | jq -r '.[0].iid // empty')
      if [ -n "$IID" ]; then
        glab api "projects/$P/merge_requests/$IID" | jq -r '.head_pipeline.status // empty'
      fi >"$CACHE.tmp"
      mv "$CACHE.tmp" "$CACHE"
    ) >/dev/null 2>&1 &
  fi
  case $(<"$CACHE") in
    success) LINE1="$LINE1  ${GREEN}✓${OFF}" ;;
    failed) LINE1="$LINE1  ${RED}✗${OFF}" ;;
    running|pending|created|preparing|waiting_for_resource) LINE1="$LINE1  ${YELLOW}●${OFF}" ;;
    canceled|skipped|manual) LINE1="$LINE1  ${DIM}○${OFF}" ;;
  esac
fi
printf '%s\n' "$LINE1"

# Line 2: model + effort + context window + session (5h) + week (7d) usage
LINE2="${CYAN}[$MODEL${EFFORT:+ · $EFFORT}]${OFF} ctx $(bar "$CTX") ${CTX}%"
if [ -n "$SESS" ]; then
  S=$(printf '%.0f' "$SESS")
  EXTRA=""
  if [ -n "$RESET" ]; then
    MINS=$(((RESET - $(date +%s)) / 60))
    ((MINS > 0)) && EXTRA=$(printf ' %dh%02dm' $((MINS / 60)) $((MINS % 60)))
  fi
  LINE2="$LINE2  ·  session $(bar "$S") ${S}%${DIM}${EXTRA}${OFF}"
fi
[ -n "$WEEK" ] && LINE2="$LINE2  ·  week $(printf '%.0f' "$WEEK")%"
printf '%s\n' "$LINE2"
