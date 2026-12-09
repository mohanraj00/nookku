#!/usr/bin/env bash
# Run the commands of docs/how-to/gate-untrusted-code.md in their order, on a GitHub-hosted
# Ubuntu runner, and check the results. A change of a command on the page needs the same change
# here.
#
# usage: bash scripts/guide_untrusted.sh    (in a job with a checkout of nookku and with uv)
#
# Caution: the script makes an account and a sudo rule. It refuses each other machine.
# Differences from the page: the wheel comes from the checkout, and ENTRY_ACCOUNT can give a
# different account name if a step before made nookku-entry.
set -euo pipefail

if [ "$(uname -s)" != Linux ] || [ "${RUNNER_ENVIRONMENT:-}" != github-hosted ]; then
  echo "Run this script only on a GitHub-hosted Linux runner." >&2
  exit 1
fi

account="${ENTRY_ACCOUNT:-nookku-entry}"
checkout="$GITHUB_WORKSPACE"
# Next to the checkout, so that the toy project has the same parent folders as a checkout.
work="$(dirname "$checkout")/nookku-guide"
egress='{"model_apis": [], "backends": [], "mcp_servers": [], "databases": [], "other": []}'
unset NOOKKU_HOME NOOKKU_TESTS_DIR

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

# expect CODE TEXT COMMAND...: the command gives this exit code, and its output has this text.
expect() {
  local want="$1" text="$2" code=0
  shift 2
  echo "+ $*"
  output="$("$@" 2>&1)" || code=$?
  printf '%s\nexit %s\n' "$output" "$code"
  [ "$code" = "$want" ] || fail "the exit code is $code, and the page says $want"
  case "$output" in *"$text"*) ;; *) fail "the output does not have: $text" ;; esac
}

gate_folders() {
  if [ -d .nookku/gates ]; then find .nookku/gates -mindepth 1 -maxdepth 1 -type d | wc -l; else echo 0; fi
}

# refuses TEXT COMMAND...: exit 2 before the first test, with no new gate folder.
refuses() {
  local before
  before="$(gate_folders)"
  expect 2 "$@"
  case "$output" in "nookku: no test started:"*) ;; *) fail "the refusal has a different start" ;; esac
  [ "$(gate_folders)" = "$before" ] || fail "the refusal made a gate folder"
}

# The result of the last gate run in the variable output is an untrusted pass with empty lists.
check_result() {
  gate_id="$(printf '%s\n' "$output" | sed -n 's/^Gate \(gate-[^:]*\): .*/\1/p')"
  [ -n "$gate_id" ] || fail "the output has no gate id"
  jq -e '.verdict == "pass" and .entry_trust == {"mode": "untrusted", "runner": "account"}
    and (.tests | length == 1) and all(.tests[]; .entry_supplied == [])' \
    ".nookku/gates/$gate_id/result.json" || fail "result.json is not an untrusted pass"
}

# project FOLDER: a new Git repo with the toy shop files and the gate file of the page.
project() {
  cp -R "$checkout/examples/toy-shop-docs" "$1"
  cd "$1"
  cat > gate.json <<'JSON'
{"v": 1, "entry_trust": "untrusted", "tests": [{"name": "sources", "script": "script.jsonl"}]}
JSON
  # The same gate with no entry_trust, for a result of the default mode.
  jq 'del(.entry_trust)' gate.json > gate-default.json
  # The agent of the page, with one more line for each variable on stderr (app.log).
  cat > region_agent.py <<'PY'
import os
import sys

import agent

for name in ("SHOP_REGION", "SHOP_CANARY", "PATH"):
    print(f"{name}={os.environ.get(name)}", file=sys.stderr, flush=True)
agent.main()
PY
  git init -q .
  git add -A
  git -c user.name=toy -c user.email=toy@example.com commit -q -m "Toy shop"
}

# can_pass ACCOUNT: this account can go through the home folder.
can_pass() {
  sudo -n -u "$1" -- /usr/bin/python3 -I -c \
    'import os, sys; print(os.access(sys.argv[1], os.X_OK))' "$HOME"
}

file_rights() {
  setfacl -m "u:$account:x" "$HOME"
  base="$("$(uv tool dir)/nookku/bin/python" -I -c 'import sys; print(sys.base_prefix)')"
  echo "The Python of the gate: $base"
  case "$base" in /usr) ;; *) sudo chmod -R go-w "$base" ;; esac
  chmod -R go-w "$(uv tool dir)" .
  chmod go-rwx .nookku .git keys/sources.json
}

echo "== Install Nookku (the page: uv tool install --python 3.12 nookku)"
mkdir "$work"
uv build --wheel --out-dir "$work/dist" "$checkout"
wheels=("$work"/dist/*.whl)
[ "${#wheels[@]}" = 1 ] || fail "uv build made ${#wheels[@]} wheels"
uv tool install --python 3.12 "${wheels[0]}"
hash -r
# The page calls nookku with no path. This must be the command of the install above.
[ "$(readlink -f "$(command -v nookku)")" = "$(readlink -f "$(uv tool dir)/nookku/bin/nookku")" ] ||
  fail "the nookku command on the PATH is not the installed tool"

echo "== Prepare the host, step 1: install cron, at and acl"
sudo apt-get update -qq && sudo apt-get install -y -qq acl at cron

echo "== Step 2: make a new system account"
sudo useradd --system --no-create-home --shell /usr/sbin/nologin "$account"

echo "== Step 3: deny cron and at"
echo "$account" | sudo tee -a /etc/cron.deny /etc/at.deny
if grep -sx "$account" /etc/cron.allow /etc/at.allow; then fail "the account is in an allow file"; fi

echo "== Step 4: add the sudo rule"
rule="$(mktemp)"
echo "$(id -un) ALL=($account) NOPASSWD: /usr/bin/python3" > "$rule"
# GitHub runs this line of the page with no pipefail. With pipefail, an early end of grep -q can
# make the result false.
if (set +o pipefail; sudo --version | grep -q '^Sudo version'); then
  echo "Defaults:$account listpw=never" >> "$rule"
fi
sudo visudo -cf "$rule"
sudo install -m 0440 -o root -g root "$rule" "/etc/sudoers.d/$account"

echo "== Step 5: check ptrace_scope"
scope="$(cat /proc/sys/kernel/yama/ptrace_scope)"
case "$scope" in 1 | 2 | 3) echo "$scope" ;; *) fail "ptrace_scope is $scope" ;; esac

echo "== Part A: the steps of the page, with entry_env and the default ~/.nookku"
project "$work/steps"
nookku init plugin --entry "python3 region_agent.py" --spec APP_SPEC.md --entry-env SHOP_REGION
jq -e '.entry_env == ["SHOP_REGION"]' .nookku/config.json || fail "init did not write entry_env"
echo "$egress" | nookku register
# A private home folder, as on a host with more than one user. The page gives the right to pass only
# to the entry account.
chmod go-rwx "$HOME"
[ "$(can_pass "$account")" = False ] || fail "the entry account can pass a private home folder"
file_rights
[ "$(can_pass "$account")" = True ] || fail "the entry account cannot pass the home folder"
[ "$(can_pass nobody)" = False ] || fail "a different account can pass the home folder"
home="${NOOKKU_HOME:-$HOME/.nookku}"
mkdir -p "$home" && chmod go-rwx "$home"

run=(nookku gate run gate.json --subject "sha256:ab12cd34")
export SHOP_CANARY=canary
echo "-- The refusals of the page"
refuses "the gate file requires --entry-account" "${run[@]}"
refuses "the variable SHOP_REGION of entry_env is not set" \
  env -u SHOP_REGION "${run[@]}" --entry-account "$account"
export SHOP_REGION=toy-region
chmod go+r keys/sources.json
refuses "the entry account can read '$PWD/keys/sources.json'. Remove that access" \
  "${run[@]}" --entry-account "$account"
chmod go-rwx keys/sources.json

echo "-- Run the gate, and verify the result by its gate id"
expect 0 "Gate verdict: pass. Subject: sha256:ab12cd34" "${run[@]}" --entry-account "$account"
check_result
expect 0 "Gate verdict: pass." \
  nookku gate verify "$gate_id" --entry-trust untrusted --no-entry-supplied
log=".nookku/tests/$(jq -r '.tests[0].test' ".nookku/gates/$gate_id/result.json")/app.log"
cat "$log"
grep -qx "SHOP_REGION=toy-region" "$log" || fail "the entry did not get SHOP_REGION"
grep -qx "SHOP_CANARY=None" "$log" || fail "the entry got a variable that entry_env does not name"
grep -qx "PATH=None" "$log" || fail "the entry got PATH"
[ -f "$home/seals/$gate_id.json" ] || fail "the copy of the seal is not in $home"

echo "-- A result of the default mode does not pass the verify of the page"
echo "$egress" | nookku register
expect 0 "Gate verdict: pass." nookku gate run gate-default.json --subject "sha256:ab12cd34"
expect 0 "Gate verdict: pass." nookku gate verify
expect 2 "The result does not record the required entry mode untrusted." \
  nookku gate verify --entry-trust untrusted --no-entry-supplied
expect 2 "--no-entry-supplied requires --entry-trust untrusted." \
  nookku gate verify --no-entry-supplied

echo "== Part B: the steps of the complete CI job, with NOOKKU_HOME in RUNNER_TEMP"
unset SHOP_REGION SHOP_CANARY
project "$work/job"
nookku init plugin --entry "python3 agent.py" --spec APP_SPEC.md
echo "$egress" | nookku register
file_rights
mkdir -m 700 "$RUNNER_TEMP/nookku-home"
export NOOKKU_HOME="$RUNNER_TEMP/nookku-home" # The job writes this line to GITHUB_ENV.
expect 0 "Gate verdict: pass. Subject: git:$GITHUB_SHA" \
  nookku gate run gate.json --subject "git:$GITHUB_SHA" --entry-account "$account"
check_result
expect 0 "Gate $gate_id: " nookku gate verify --entry-trust untrusted --no-entry-supplied
[ -f "$NOOKKU_HOME/seals/$gate_id.json" ] || fail "the copy of the seal is not in $NOOKKU_HOME"

echo "PASS: the commands of the page gave the results that the page says."
