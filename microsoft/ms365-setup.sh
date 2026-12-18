#!/usr/bin/env bash
# ms365-setup.sh: connect a Hermes agent on this Mac to one Microsoft 365 account
# (delegated device-code sign-in, no client secret).
#
# Needs the tenant and the app registration it signs in through:
#   export MS365_TENANT_ID=<directory (tenant) ID>
#   export MS365_CLIENT_ID=<application (client) ID>
#
# Usage:
#   ./ms365-setup.sh --user assistant@example.com            # full setup + sign-in
#   ./ms365-setup.sh --user assistant@example.com --login-only   # sign in again later
#   ./ms365-setup.sh --user assistant@... --name assistant --timezone Europe/London
#   ./ms365-setup.sh --user assistant@... --dry-run                       # show what would change
#
# One run per account. Each account gets its own Hermes MCP entry (ms365_<name>),
# its own token cache (~/.hermes/ms365/<name>/) and a username pin.
# Nothing per-Mac is stored in this script: the account comes from --user and
# paths come from $HOME.

set -euo pipefail

# ---- Tenant and app registration (identifiers, not secrets) ----
TENANT_ID="${MS365_TENANT_ID:-}"
CLIENT_ID="${MS365_CLIENT_ID:-}"
[[ -n "$TENANT_ID" && -n "$CLIENT_ID" ]] || {
  echo "Set MS365_TENANT_ID and MS365_CLIENT_ID first (see docs/SETUP.md, 'The Microsoft app registration')." >&2; exit 2; }
# Pinned: a different version or flag set can request different scopes and
# bring back the admin "Approval required" screen. Change on purpose only.
PKG="@softeria/ms-365-mcp-server@0.204.0"
PRESETS="${MS365_PRESETS:-mail,calendar,tasks,work,teams,teams-write}"
ALLOWED_SCOPES="${MS365_SCOPES:-Mail.ReadWrite Mail.ReadWrite.Shared Mail.Send Mail.Send.Shared Calendars.ReadWrite Calendars.ReadWrite.Shared Tasks.ReadWrite User.Read User.ReadBasic.All Sites.ReadWrite.All Chat.ReadWrite Chat.Create ChatMessage.Send offline_access}"
HERMES_CONFIG="${HERMES_CONFIG:-$HOME/.hermes/config.yaml}"
# Which npx Hermes starts the connector with. The default, plain "npx", lets Hermes use the Node it
# ships with. On some Hermes versions the connector never answers under that Node; then set this to
# the full path of the Mac's own npx (ms365-add-account.sh does that by itself when the test fails).
NPX_CMD="${MS365_NPX:-npx}"

# Tools Hermes must not load (draft-only agent). Remove lines here to allow them.
EXCLUDE_TOOLS=(
  "send-*" "*-send-*" "forward-*"
  "reply-mail-message" "reply-all-mail-message"
  "reply-shared-mailbox-mail" "reply-all-shared-mailbox-mail"
  "delete-*"
  "accept-calendar-event" "decline-calendar-event"
  "tentatively-accept-calendar-event" "cancel-calendar-event"
)

# ---- Args ----
USER_EMAIL="" NAME="" TZ_NAME="$(readlink /etc/localtime 2>/dev/null | sed 's|.*/zoneinfo/||')" LOGIN_ONLY=0 DRY_RUN=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --user) USER_EMAIL="$2"; shift 2 ;;
    --name) NAME="$2"; shift 2 ;;
    --timezone) TZ_NAME="$2"; shift 2 ;;
    --login-only) LOGIN_ONLY=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done
[[ -n "$USER_EMAIL" ]] || { echo "Missing --user <email>" >&2; exit 2; }
if [[ -n "${MS365_DOMAIN:-}" ]]; then   # optional guard against a mistyped address
  [[ "$USER_EMAIL" == *@"$MS365_DOMAIN" ]] || { echo "Expected an @$MS365_DOMAIN address, got: $USER_EMAIL" >&2; exit 2; }
fi
[[ "$USER_EMAIL" == *@*.* ]] || { echo "Give a full account address with --user, got: $USER_EMAIL" >&2; exit 2; }
NAME="${NAME:-$(echo "${USER_EMAIL%@*}" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9_\n' '_')}"
SERVER_KEY="ms365_${NAME}"
CACHE_DIR="$HOME/.hermes/ms365/${NAME}"

say()  { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[31mFAILED: %s\033[0m\n' "$*" >&2; exit 1; }

server_env() {
  env MS365_MCP_CLIENT_ID="$CLIENT_ID" \
      MS365_MCP_TENANT_ID="$TENANT_ID" \
      MS365_MCP_EXPECTED_USERNAME="$USER_EMAIL" \
      MS365_MCP_TOKEN_CACHE_PATH="$CACHE_DIR/.token-cache.json" \
      MS365_MCP_SELECTED_ACCOUNT_PATH="$CACHE_DIR/.selected-account.json" \
      npx -y "$PKG" --org-mode --preset "$PRESETS" --allowed-scopes "$ALLOWED_SCOPES" "$@"
}

# ---- 1. Prerequisites ----
say "Checking prerequisites"
[[ "$(uname)" == "Darwin" ]] || fail "This script is for macOS."
if ! command -v npx >/dev/null 2>&1; then
  # nvm installs are not on PATH in non-login shells
  [[ -s "$HOME/.nvm/nvm.sh" ]] && { set +u; . "$HOME/.nvm/nvm.sh"; set -u; }
fi
if ! command -v npx >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    say "Node not found; installing Node LTS with Homebrew"
    brew install node@22 && brew link --overwrite --force node@22
  else
    fail "Node (npx) and Homebrew are both missing. Install Homebrew from https://brew.sh, then rerun."
  fi
fi
command -v hermes >/dev/null 2>&1 || fail "Hermes Agent is not installed or not on PATH. Install Hermes first, then rerun."
command -v python3 >/dev/null 2>&1 || fail "python3 is missing (install Xcode Command Line Tools: xcode-select --install)."
echo "Node $(node -v), $(hermes --version 2>/dev/null | head -1)"
echo "Account: $USER_EMAIL   Hermes server: $SERVER_KEY   Token cache: $CACHE_DIR"

if [[ $DRY_RUN -eq 0 ]]; then
  mkdir -p "$CACHE_DIR"
  chmod 700 "$HOME/.hermes/ms365" "$CACHE_DIR"
fi

# ---- 2. Microsoft sign-in (device code) ----
do_login() {
  say "Microsoft sign-in for $USER_EMAIL"
  echo "A link and a code will appear below. Open the link on any device,"
  echo "enter the code and sign in as $USER_EMAIL (password + 2-factor)."
  echo "The code expires after about 15 minutes. Waiting for you to finish..."
  echo
  (cd "$CACHE_DIR" && server_env --login 2>&1 | grep -v -e 'trust settings' -e '^npm ')
  say "Checking the saved sign-in"
  local out
  out="$(cd "$CACHE_DIR" && server_env --verify-login 2>&1 | grep -v -e 'trust settings' -e '^npm ' || true)"
  echo "$out"
  echo "$out" | grep -qi '"success": *true' || fail "Sign-in not confirmed. If Microsoft showed 'Approval required', stop: an admin must approve the app registration for the organisation first."
  echo "Signed in. Saved to $CACHE_DIR (keep this folder private)."
}

if [[ $LOGIN_ONLY -eq 1 ]]; then
  [[ $DRY_RUN -eq 1 ]] && { echo "(dry run) would run the sign-in for $USER_EMAIL"; exit 0; }
  do_login
  say "Done. Hermes will use the new sign-in on its next ms365 call."
  exit 0
fi

# ---- 3. Download the pinned server once ----
if [[ $DRY_RUN -eq 0 ]]; then
  say "Fetching $PKG"
  (cd "$CACHE_DIR" && npx -y "$PKG" --version 2>&1 | grep -v -e 'trust settings' -e '^npm ' | tail -1)
fi

# ---- 4. Sign in before adding the Hermes entry (the username pin stops the
#         server starting until this account is in the cache) ----
if [[ $DRY_RUN -eq 0 ]]; then do_login; fi

# ---- 5. Add or replace the Hermes MCP entry ----
say "Updating Hermes config ($HERMES_CONFIG)"
[[ -f "$HERMES_CONFIG" ]] || fail "No Hermes config at $HERMES_CONFIG. Run 'hermes setup' first."
BACKUP="$HERMES_CONFIG.bak.pre-${SERVER_KEY}_$(date +%Y%m%d_%H%M%S)"
[[ $DRY_RUN -eq 0 ]] && cp -p "$HERMES_CONFIG" "$BACKUP"

EXCLUDES="$(printf '%s\n' "${EXCLUDE_TOOLS[@]}")" \
SERVER_KEY="$SERVER_KEY" PKG="$PKG" PRESETS="$PRESETS" ALLOWED_SCOPES="$ALLOWED_SCOPES" \
TZ_NAME="$TZ_NAME" CLIENT_ID="$CLIENT_ID" TENANT_ID="$TENANT_ID" USER_EMAIL="$USER_EMAIL" NPX_CMD="$NPX_CMD" \
CACHE_DIR="$CACHE_DIR" HERMES_CONFIG="$HERMES_CONFIG" DRY_RUN="$DRY_RUN" \
python3 -I - <<'PY'
import os, re, sys
e = os.environ
q = lambda s: '"' + s.replace('\\', '\\\\').replace('"', '\\"') + '"'
key = e["SERVER_KEY"]
block = [f"  {key}:",
         f"    command: {e['NPX_CMD'] if e['NPX_CMD'] == 'npx' else q(e['NPX_CMD'])}",
         "    args:",
         *[f"      - {q(a)}" for a in ["-y", e["PKG"], "--org-mode", "--preset", e["PRESETS"],
                                       "--allowed-scopes", e["ALLOWED_SCOPES"],
                                       "--default-timezone", e["TZ_NAME"]]],
         "    env:",
         f"      MS365_MCP_CLIENT_ID: {q(e['CLIENT_ID'])}",
         f"      MS365_MCP_TENANT_ID: {q(e['TENANT_ID'])}",
         f"      MS365_MCP_EXPECTED_USERNAME: {q(e['USER_EMAIL'])}",
         f"      MS365_MCP_TOKEN_CACHE_PATH: {q(e['CACHE_DIR'] + '/.token-cache.json')}",
         f"      MS365_MCP_SELECTED_ACCOUNT_PATH: {q(e['CACHE_DIR'] + '/.selected-account.json')}",
         "    connect_timeout: 90",
         "    timeout: 120",
         "    tools:",
         "      exclude:",
         *[f"        - {q(t)}" for t in e["EXCLUDES"].splitlines() if t]]
path = e["HERMES_CONFIG"]
lines = open(path).read().splitlines()

# drop an existing entry for this key (two-space key under mcp_servers until the next sibling/top-level key)
out, i, in_mcp, replaced = [], 0, False, False
while i < len(lines):
    ln = lines[i]
    if re.match(r"^\S", ln):
        in_mcp = ln.startswith("mcp_servers:")
    if in_mcp and ln.rstrip() == f"  {key}:":
        i += 1
        while i < len(lines) and (lines[i].startswith("   ") or lines[i].strip() == ""):
            i += 1
        replaced = True
        continue
    out.append(ln); i += 1

# insert under mcp_servers (create the section if missing or written as {})
idx = next((n for n, ln in enumerate(out) if re.match(r"^mcp_servers:\s*(\{\s*\})?\s*$", ln)), None)
if idx is None:
    out += ["mcp_servers:"] + block
else:
    out[idx] = "mcp_servers:"
    out[idx+1:idx+1] = block

text = "\n".join(out) + "\n"
if e["DRY_RUN"] == "1":
    print("\n".join(block)); print("(dry run: config not written)"); sys.exit(0)
open(path, "w").write(text)
print(("Replaced" if replaced else "Added") + f" '{key}' in {path}")
PY
[[ $DRY_RUN -eq 1 ]] && exit 0
echo "Backup: $BACKUP"

# ---- 6. Check Hermes can load it ----
if [[ "${MS365_SKIP_TEST:-0}" == "1" ]]; then   # ms365-add-account.sh runs its own check, with a fallback
  say "Entry written for $SERVER_KEY (the connection check is left to the caller)"
  exit 0
fi
say "Checking Hermes can connect to $SERVER_KEY"
# Capture the list first: piping it into `grep -q` fails under pipefail when grep exits early.
LISTED="$(hermes mcp list 2>/dev/null || true)"
if grep -q "$SERVER_KEY" <<<"$LISTED"; then
  TEST_LOG="$(mktemp -t ms365-test)"
  if hermes mcp test "$SERVER_KEY" >"$TEST_LOG" 2>&1; then
    echo "Connected. Hermes hides the excluded send/delete tools when the agent runs."
  else
    tail -20 "$TEST_LOG"; rm -f "$TEST_LOG"
    fail "Hermes could not connect. If it timed out, try the Mac's own Node: MS365_NPX=\"\$(command -v npx)\" $0 --user $USER_EMAIL   Config backup: $BACKUP"
  fi
  rm -f "$TEST_LOG"
else
  cp -p "$BACKUP" "$HERMES_CONFIG"
  fail "Hermes did not read the new entry, so the config was restored from the backup."
fi

say "Done: $USER_EMAIL is connected to Hermes as '$SERVER_KEY'."
echo "Test it:  hermes chat -Q --oneshot -q \"Using only the $SERVER_KEY tools, list my 5 most recent emails (sender and subject only).\""
echo "Sign in again later:  $0 --user $USER_EMAIL --login-only"
echo "If Hermes was already running as a gateway:  hermes gateway restart"
