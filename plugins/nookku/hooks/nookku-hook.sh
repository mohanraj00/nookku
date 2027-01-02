#!/bin/sh
# The command hook of the nookku plugin, for Claude Code and for Codex. The argument is the hook
# event. The hook runs `nookku hook` from PATH, which holds each rule (SPEC.md section 5).
#
# If nookku is not on PATH, this script fails closed. In relay mode or during a test, it blocks
# the prompt and denies the tool call. With no state folder, it does nothing.
#
# hooks.json has "onFailure": "block" for Claude Code, so an error or a timeout of this script
# blocks the prompt or the tool call (#679). The plugin runs in each project. Thus, if no test
# runs and relay mode is off, an error of `nookku hook` must not block the work of the user.

event=$1
# Codex sets PLUGIN_ROOT for a plugin hook, and Claude Code does not
# (proofs/spikes/codex-plugin.json, proofs/plugin/load.json).
if [ -n "${PLUGIN_ROOT:-}" ]; then
  harness=codex
else
  harness=claude-code
fi
root=.
# A Codex hook can inherit CLAUDE_PROJECT_DIR from a Claude Code session of another project.
if [ "$harness" = claude-code ] && [ -n "${CLAUDE_PROJECT_DIR:-}" ]; then
  root=$CLAUDE_PROJECT_DIR
fi
state="$root/.nookku"

# Exit 0 if a test runs or relay mode is on.
relay_on() {
  [ -d "$state" ] || return 1
  [ -e "$state/current.json" ] && return 0
  [ -e "$state/mode" ] || return 1
  # A mode file that cannot be read, or that does not say off, counts as relay mode on.
  mode=$(tr -d ' \t\r\n' <"$state/mode" 2>/dev/null) || return 0
  [ "$mode" != off ]
}

if command -v nookku >/dev/null 2>&1; then
  if relay_on; then
    exec nookku hook --harness "$harness"
  fi
  nookku hook --harness "$harness"
  code=$?
  # nookku hook exits with 0, or with 2 to block. Each other code is an error.
  case $code in
    0 | 2) exit "$code" ;;
  esac
  # The prompt `nookku start` can turn relay mode on before the error.
  if relay_on; then
    exit 2
  fi
  echo "nookku: the hook failed with exit code $code. No test runs, so it blocks nothing." >&2
  exit 0
fi

cat >/dev/null
relay_on || exit 0

missing="nookku: relay mode is on, but the nookku command is not on PATH. Install it with: uv tool install nookku."
case "$event" in
  UserPromptSubmit)
    printf '{"decision": "block", "reason": "%s Nothing was sent."}\n' "$missing"
    ;;
  PreToolUse)
    printf '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "%s The tool call did not run."}}\n' "$missing"
    ;;
esac
exit 0
