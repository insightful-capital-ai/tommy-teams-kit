#!/usr/bin/env bash
# ms365-add-account.sh: run the whole Microsoft 365 -> Hermes setup for one account.
#
# Usage (in Terminal, with the account owner ready to sign in):
#   bash microsoft/ms365-add-account.sh assistant@example.com
#
# Options:
#   --dry-run       only show the config block that would be added
#   --config-only   skip the sign-in; (re)add the Hermes entry for an account that is already signed in
#   --no-restart    don't restart the gateway or run the email test at the end
#   --no-browser    don't open the sign-in page or copy the code to the clipboard
#
# It wraps ms365-setup.sh and adds these fixes:
#   - shows the sign-in code even when output is not a terminal, opens the Microsoft
#     sign-in page in the browser and copies the code to the clipboard
#   - the setup script's last check can fail (pipefail + grep -q bug) and
#     restores its backup after a good sign-in; this re-adds the same config block
#     without a second sign-in
#   - if Hermes cannot reach the connector with the Node it ships with (it times out on some
#     Hermes versions), switches the entry to the Mac's own Node and tests again
#   - restarts the gateway and runs one read-only test through Hermes
# It never sends mail, and it does not change the pinned version, presets or scopes:
# the config block always comes from the setup script's own --dry-run output.
# Set MS365_NPX=/full/path/to/npx to start with a particular Node instead of Hermes' own.

set -uo pipefail

SETUP="${MS365_SETUP_SCRIPT:-$(cd "$(dirname "$0")" && pwd)/ms365-setup.sh}"
CONFIG="${HERMES_CONFIG:-$HOME/.hermes/config.yaml}"
EMAIL="" DRY=0 CONFIG_ONLY=0 RESTART=1 BROWSER=1
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --config-only) CONFIG_ONLY=1 ;;
    --no-restart) RESTART=0 ;;
    --no-browser) BROWSER=0 ;;
    -h|--help) sed -n '2,24p' "$0"; exit 0 ;;
    -*) echo "Unknown option: $a" >&2; exit 2 ;;
    *) EMAIL="$a" ;;
  esac
done

say()  { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[31mFAILED: %s\033[0m\n' "$*" >&2; exit 1; }

[[ -n "$EMAIL" ]] || fail "Give the account, e.g.: bash $0 assistant@example.com"
[[ -f "$SETUP" ]] || fail "Setup script not found at $SETUP (set MS365_SETUP_SCRIPT to its path)."
command -v hermes >/dev/null 2>&1 || fail "Hermes is not installed or not on PATH."
command -v node   >/dev/null 2>&1 || fail "Node is not installed."

# Same naming rule as the setup script
NAME="$(echo "${EMAIL%@*}" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9_\n' '_')"
KEY="ms365_${NAME}"
CACHE="$HOME/.hermes/ms365/${NAME}/.token-cache.json"

# ---- 1. Dry run: get the exact config block from the setup script ----
say "Config block for $EMAIL (from the setup script's dry run)"
BLOCK="$(bash "$SETUP" --user "$EMAIL" --dry-run 2>&1 | sed -n "/^  ${KEY}:/,\$p" | grep -v '^(dry run')"
[[ -n "$BLOCK" ]] || { bash "$SETUP" --user "$EMAIL" --dry-run; fail "The dry run did not produce a config block."; }
echo "$BLOCK"
[[ $DRY -eq 1 ]] && exit 0

# Capture the list first. Piping `hermes mcp list` straight into `grep -q` fails under
# `pipefail`: grep exits at the first match, hermes then exits 120 on the closed pipe.
# (That is why the setup script's own final check fails and restores its backup.)
entry_present() {
  local listed
  grep -q "^  ${KEY}:" "$CONFIG" || return 1
  listed="$(hermes mcp list 2>/dev/null)"
  grep -q "$KEY" <<<"$listed"
}

# Add (or replace) the block under mcp_servers, the same way the setup script does
add_entry() {
  local backup="$CONFIG.bak.pre-${KEY}_$(date +%Y%m%d_%H%M%S)"
  cp -p "$CONFIG" "$backup" || return 1
  echo "Backup: $backup"
  BLOCK="$BLOCK" KEY="$KEY" CONFIG="$CONFIG" python3 -I - <<'PY'
import os, re
key, path = os.environ["KEY"], os.environ["CONFIG"]
block = os.environ["BLOCK"].splitlines()
lines = open(path).read().splitlines()
out, i, in_mcp = [], 0, False
while i < len(lines):
    ln = lines[i]
    if re.match(r"^\S", ln):
        in_mcp = ln.startswith("mcp_servers:")
    if in_mcp and ln.rstrip() == f"  {key}:":
        i += 1
        while i < len(lines) and (lines[i].startswith("   ") or lines[i].strip() == ""):
            i += 1
        continue
    out.append(ln); i += 1
idx = next((n for n, ln in enumerate(out) if re.match(r"^mcp_servers:\s*(\{\s*\})?\s*$", ln)), None)
if idx is None:
    out += ["mcp_servers:"] + block
else:
    out[idx] = "mcp_servers:"
    out[idx+1:idx+1] = block
open(path, "w").write("\n".join(out) + "\n")
print(f"Added '{key}' to {path}")
PY
}

# ---- 2. Sign-in + config, using the setup script ----
RC=0
if [[ $CONFIG_ONLY -eq 0 ]]; then
  say "Running the setup script (a Microsoft link and code will appear; the account owner signs in)"
  echo "If Microsoft shows 'Approval required': do NOT submit the request. Press Ctrl-C and tell IT."
  # Run under a pseudo-terminal (otherwise the sign-in code is held back when output is
  # not a terminal) and watch the output for the Microsoft link and code.
  opened=0 RC=1
  while IFS= read -r line; do
    line="${line%$'\r'}"
    if [[ "$line" == __MS_RC__* ]]; then RC="${line#__MS_RC__}"; continue; fi
    printf '%s\n' "$line"
    if [[ $opened -eq 0 && "$line" =~ (https://([a-z]+\.)*microsoft(online)?\.com/[^[:space:]]*).*code[[:space:]]+([A-Z0-9]{6,12}) ]]; then
      opened=1
      url="${BASH_REMATCH[1]}" code="${BASH_REMATCH[4]}"
      if [[ $BROWSER -eq 1 ]]; then
        printf '%s' "$code" | pbcopy 2>/dev/null && echo "(code $code copied to the clipboard: paste it with Cmd-V)"
        open "$url" 2>/dev/null && echo "(opened $url in the browser)"
      fi
    fi
  done < <(MS365_SKIP_TEST=1 script -q /dev/null bash "$SETUP" --user "$EMAIL" </dev/null 2>&1; echo "__MS_RC__$?")
fi

# ---- 3. If the script's config edit didn't stick, re-add it (no second sign-in) ----
if [[ $RC -ne 0 || $CONFIG_ONLY -eq 1 ]] && ! entry_present; then
  [[ -s "$CACHE" ]] || fail "No saved sign-in for $EMAIL (code expired, or approval needed?). Run this again for a new code."
  say "Sign-in is saved; adding the Hermes entry"
  for try in 1 2 3; do
    add_entry || fail "Could not write $CONFIG"
    sleep 5
    entry_present && break
    echo "Hermes does not list the entry yet (try $try of 3); trying again..."
    [[ $try -eq 3 ]] && fail "Hermes still does not list '$KEY'. Check $CONFIG, then run: bash $0 $EMAIL --config-only"
  done
fi
entry_present || fail "'$KEY' is not in the Hermes config."

# The Mac's own npx: the first one that is not inside Hermes' folder and has node beside it.
own_npx() {
  local c real dir
  while IFS= read -r c; do
    [[ -n "$c" && -x "$c" ]] || continue
    real="$(python3 -I -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$c" 2>/dev/null || echo "$c")"
    [[ "$c" == "$HOME/.hermes/"* || "$real" == "$HOME/.hermes/"* ]] && continue
    dir="$(dirname "$c")"; [[ -x "$dir/node" ]] || { dir="$(dirname "$real")"; c="$dir/npx"; }
    [[ -x "$dir/node" && -x "$c" ]] || continue
    printf '%s' "$c"; return 0
  done < <(which -a npx 2>/dev/null; printf '%s\n' /opt/homebrew/bin/npx /usr/local/bin/npx "$HOME/.local/bin/npx" \
           "$HOME"/.nvm/versions/node/*/bin/npx "$HOME/.volta/bin/npx")
  return 1
}

say "Checking Hermes can connect to $KEY"
LOG="$(mktemp -t ms365-add)"
if hermes mcp test "$KEY" >"$LOG" 2>&1; then
  grep -E "Connected|Tools discovered" "$LOG"
else
  tail -8 "$LOG"
  # Hermes starts a plain "npx" with the Node it ships with. An entry with a full path keeps the
  # Mac's own Node, so write the same block again with that path and test once more.
  ALT="$(own_npx || true)"
  if [[ -n "${MS365_NPX:-}" || -z "$ALT" ]]; then
    rm -f "$LOG"; fail "Hermes could not connect to $KEY, and there is no other Node on this Mac to try."
  fi
  say "No answer with Hermes' own Node. Trying the Mac's Node ($ALT, $("$(dirname "$ALT")/node" -v 2>/dev/null))"
  BLOCK="$(MS365_NPX="$ALT" bash "$SETUP" --user "$EMAIL" --dry-run 2>&1 | sed -n "/^  ${KEY}:/,\$p" | grep -v '^(dry run')"
  [[ -n "$BLOCK" ]] || { rm -f "$LOG"; fail "Could not build the config block for $ALT."; }
  add_entry || { rm -f "$LOG"; fail "Could not write $CONFIG"; }
  sleep 3
  if hermes mcp test "$KEY" >"$LOG" 2>&1; then
    grep -E "Connected|Tools discovered" "$LOG"
    echo "Kept: '$KEY' now starts with $ALT."
  else
    tail -20 "$LOG"; rm -f "$LOG"; fail "Hermes could not connect to $KEY with either Node."
  fi
fi
rm -f "$LOG"

[[ $RESTART -eq 1 ]] || { say "Done (gateway not restarted)."; exit 0; }

# ---- 4. Restart the gateway and run one read-only test through Hermes ----
say "Restarting the Hermes gateway"
hermes gateway restart 2>&1 | grep -v "Command helper"
sleep 5
hermes gateway status 2>&1 | grep -E "Gateway is|supervised" || echo "Check the gateway with: hermes gateway status"

say "Test: 5 most recent emails for $EMAIL (read only)"
hermes chat -Q --oneshot -q "Using only the ${KEY} tools, list my 5 most recent emails (sender and subject only). Read only: do not send, reply, forward, move or delete anything." 2>&1 | grep -v -e "Command helper" -e "^session_id:"

say "Done: $EMAIL is connected to Hermes as '$KEY'."
echo "Token cache: $(dirname "$CACHE")  (keep private)"
echo "Sign in again later: bash $SETUP --user $EMAIL --login-only"
