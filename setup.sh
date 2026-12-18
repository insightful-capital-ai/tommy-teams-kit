#!/usr/bin/env bash
# setup.sh: put an assistant like Tommy on this Mac, for any Microsoft 365 account and any owner.
#
#   ./setup.sh              ask for the details, then run every step
#   ./setup.sh --dry-run    show what each step would do and change nothing
#   ./setup.sh <step>       run one step again: files | plugins | connect | profiles | login | service | check
#   Answers can be given ahead of time as SETUP_<config key>=value, e.g. SETUP_tommy_upn=robin@contoso.com
#
# What you need first (docs/SETUP.md has the detail):
#   - Hermes installed on this Mac, with its gateway running as a service
#   - the assistant's own Microsoft 365 account, with a Teams licence
#   - the tenant ID and the client ID of an app registration that allows device-code sign-in
# Nobody types a password into this script. The two sign-ins show a code that the account's
# owner enters on Microsoft's own page.
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"
DIR="${TOMMY_DIR:-$HOME/tommy-teams}"
HERMES_HOME_DIR="$HOME/.hermes"
DRY=0 STEP="all"
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    files|plugins|connect|profiles|login|service|check|all) STEP="$a" ;;
    -h|--help) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $a" >&2; exit 2 ;;
  esac
done

say()  { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
fail() { printf '\nStopped: %s\n' "$*" >&2; exit 1; }
run()  { if [[ $DRY -eq 1 ]]; then printf '   would run: %s\n' "$*"; else "$@"; fi; }
want() { [[ "$STEP" == "all" || "$STEP" == "$1" ]]; }
cfg()  { /usr/bin/python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]) or "")' "$DIR/config.json" "$1" 2>/dev/null || true; }
ask()  { # ask <config key> <question> <default>
  local cur ans="" env="SETUP_$1"; cur="$(cfg "$1")"; cur="${cur:-$3}"
  if [[ -n "${!env:-}" ]]; then printf '%s' "${!env}"; return; fi      # answered ahead of time: SETUP_<key>=value
  if [[ -t 0 ]]; then read -r -p "$2${cur:+ [$cur]}: " ans || true; fi
  printf '%s' "${ans:-$cur}"
}

HERMES="$(command -v hermes || true)"; [[ -n "$HERMES" ]] || HERMES="$HOME/.local/bin/hermes"
[[ "$(uname)" == "Darwin" ]] || fail "This script is for macOS (it installs a launchd service)."
[[ -x "$HERMES" ]] || fail "Hermes was not found. Install Hermes first."
[[ -x /usr/bin/python3 ]] || fail "/usr/bin/python3 is missing. Install Apple's command line tools: xcode-select --install"
HPY="$(ls -d "$HERMES_HOME_DIR"/tools/python-*/bin/python3 2>/dev/null | sort | tail -1 || true)"
[[ -n "$HPY" ]] || fail "Hermes' own Python was not found under $HERMES_HOME_DIR/tools."

# ---------------------------------------------------------------- 1. files and settings
if want files; then
  say "1. Files and settings ($DIR)"
  if true; then
    BOT_UPN="$(ask tommy_upn "The assistant's Microsoft 365 account" "")"
    OWNER_UPN="$(ask owner_upn "The owner's Microsoft 365 account" "")"
    OWNER_FULL="$(ask owner_full_name "The owner's full name" "")"
    OWNER_NAME="$(ask owner_name "What the owner is called in chat" "${OWNER_FULL%% *}")"
    BOT_FULL="$(ask bot_full_name "The assistant's full name" "")"
    BOT_NAME="$(ask bot_name "What the assistant is called in chat" "${BOT_FULL%% *}")"
    ORG="$(ask org_name "Company name" "")"
    TENANT="$(ask tenant_id "Microsoft tenant (directory) ID" "${MS365_TENANT_ID:-}")"
    CLIENT="$(ask client_id "App registration (client) ID" "${MS365_CLIENT_ID:-}")"
    LABEL="$(ask service_label "Name for the background service" "com.tommy-teams.watcher")"
  fi
  for v in BOT_UPN OWNER_UPN OWNER_NAME BOT_NAME TENANT CLIENT; do
    [[ -n "${!v}" ]] || fail "$v is needed. Run this in Terminal so it can ask, or answer ahead with SETUP_<key>=value."
  done
  [[ "$BOT_UPN" == *@*.* && "$OWNER_UPN" == *@*.* ]] || fail "Give both accounts as full addresses."
  if [[ $DRY -eq 1 ]]; then
    echo "   would copy the watcher into $DIR and write config.json for $BOT_NAME ($BOT_UPN), working for $OWNER_NAME ($OWNER_UPN)"
  else
    mkdir -p "$DIR/templates" "$DIR/logs"; chmod 700 "$DIR"
    cp "$REPO"/tommy-teams/*.py "$DIR/"
    cp "$REPO"/tommy-teams/templates/* "$DIR/templates/"
    [[ -e "$DIR/lines.json" ]] || cp "$REPO/tommy-teams/lines.json" "$DIR/"
    BOT_UPN="$BOT_UPN" OWNER_UPN="$OWNER_UPN" OWNER_FULL="$OWNER_FULL" OWNER_NAME="$OWNER_NAME" BOT_FULL="$BOT_FULL" \
    BOT_NAME="$BOT_NAME" ORG="$ORG" TENANT="$TENANT" CLIENT="$CLIENT" LABEL="$LABEL" HERMES="$HERMES" \
    /usr/bin/python3 -I - "$DIR/config.json" "$REPO/tommy-teams/config.example.json" <<'PY'
import json, os, re, sys
path, example = sys.argv[1], sys.argv[2]
cfg = json.load(open(path)) if os.path.exists(path) else {k: v for k, v in json.load(open(example)).items()
                                                           if k in ("tone", "scopes", "nicknames", "guest_profile", "ro_profile", "rw_profile", "owner_ms365")}
e = os.environ
short = re.split(r"[._-]", e["BOT_UPN"].split("@")[0])[0].lower()
names = [e["BOT_NAME"].lower()] + ([short] if short != e["BOT_NAME"].lower() else [])
cfg.update({"tenant_id": e["TENANT"], "client_id": e["CLIENT"], "tommy_upn": e["BOT_UPN"].lower(), "owner_upn": e["OWNER_UPN"].lower(),
            "owner_name": e["OWNER_NAME"], "owner_full_name": e["OWNER_FULL"] or e["OWNER_NAME"], "bot_name": e["BOT_NAME"],
            "bot_full_name": e["BOT_FULL"] or e["BOT_NAME"], "org_name": e["ORG"], "service_label": e["LABEL"],
            "hermes_bin": e["HERMES"], "own_tools": "ms365_" + re.sub(r"[^a-z0-9]", "_", e["BOT_UPN"].split("@")[0].lower())})
cfg.setdefault("names", names)
json.dump(cfg, open(path, "w"), indent=2)
PY
    chmod 600 "$DIR/config.json"
    echo "   wrote $DIR/config.json"
  fi
fi

[[ -f "$DIR/config.json" || $DRY -eq 1 ]] || fail "No $DIR/config.json yet. Run: ./setup.sh files"
BOT_UPN="${BOT_UPN:-$(cfg tommy_upn)}"; LABEL="${LABEL:-$(cfg service_label)}"; LABEL="${LABEL:-com.tommy-teams.watcher}"
export MS365_TENANT_ID="${TENANT:-$(cfg tenant_id)}" MS365_CLIENT_ID="${CLIENT:-$(cfg client_id)}"
OWN="$(cfg own_tools)"; GUEST="$(cfg guest_profile)"; RO="$(cfg ro_profile)"; RW="$(cfg rw_profile)"
GUEST="${GUEST:-tommyguest}"; RO="${RO:-tommyro}"; RW="${RW:-tommyrw}"

# ---------------------------------------------------------------- 2. Hermes plugins and the health check
if want plugins; then
  say "2. Hermes plugins (Teams cards and the health check)"
  for p in tuned-teams tuned-health; do
    run mkdir -p "$HERMES_HOME_DIR/plugins/$p"
    run cp -R "$REPO/hermes/plugins/$p/." "$HERMES_HOME_DIR/plugins/$p/"
    run "$HERMES" plugins enable "$p"
  done
  run mkdir -p "$HERMES_HOME_DIR/hooks/tuned-health" "$HERMES_HOME_DIR/tuned-health"
  run cp -R "$REPO/hermes/hooks/tuned-health/." "$HERMES_HOME_DIR/hooks/tuned-health/"
  if [[ $DRY -eq 1 ]]; then echo "   would list $DIR/health.py in $HERMES_HOME_DIR/tuned-health/units.json"; else
    /usr/bin/python3 -I - "$HERMES_HOME_DIR/tuned-health/units.json" "$DIR/health.py" <<'PY'
import json, os, sys
path, script = sys.argv[1], sys.argv[2]
data = json.load(open(path)) if os.path.exists(path) else {"units": []}
units = [u for u in data.get("units", []) if u.get("name") != "tommy"]
units.append({"name": "tommy", "script": script, "python": "hermes"})
data["units"] = units
json.dump(data, open(path, "w"), indent=2)
PY
  fi
fi

# ---------------------------------------------------------------- 3. the assistant's mailbox, calendar and files
if want connect; then
  say "3. Connect $BOT_UPN to Hermes (first sign-in: a code to enter on Microsoft's page)"
  if "$HERMES" mcp list 2>/dev/null | grep "$OWN" >/dev/null; then
    echo "   $OWN is already connected. To sign in again: bash microsoft/ms365-setup.sh --user $BOT_UPN --login-only"
  else
    run bash "$REPO/microsoft/ms365-add-account.sh" "$BOT_UPN"
  fi
fi

# ---------------------------------------------------------------- 4. the limited Hermes profiles
if want profiles; then
  say "4. Hermes profiles for other people ($GUEST, $RO, $RW)"
  for p in "$GUEST" "$RO" "$RW"; do
    [[ -d "$HERMES_HOME_DIR/profiles/$p" ]] || run "$HERMES" profile create "$p" --no-skills --no-alias
  done
  run "$HPY" "$DIR/tools_sync.py"
  run "$HERMES" gateway restart
  echo "   The gateway can take over a minute to come back."
fi

# ---------------------------------------------------------------- 5. the Teams sign-in
if want login; then
  say "5. Sign the watcher in to Teams as $BOT_UPN (second sign-in, same kind of code)"
  if [[ -f "$DIR/token.json" && "$STEP" == "all" ]]; then echo "   already signed in (to redo it: ./setup.sh login)"
  else run /usr/bin/python3 -I "$DIR/tommy.py" login; fi
  run /usr/bin/python3 -I "$DIR/tommy.py" whoami
fi

# ---------------------------------------------------------------- 6. the background service
if want service; then
  say "6. Background service ($LABEL)"
  PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
  if [[ $DRY -eq 1 ]]; then echo "   would write $PLIST and start it"; else
    sed -e "s|__HOME__|$HOME|g" -e "s|__DIR__|$DIR|g" -e "s|__LABEL__|$LABEL|g" -e "s|__LANG__|${LANG:-en_US.UTF-8}|g" \
      "$DIR/templates/watcher.plist.template" > "$PLIST"
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "   started. Log: $DIR/logs/tommy.log"
  fi
fi

# ---------------------------------------------------------------- 7. checks
if want check; then
  say "7. Checks"
  run /usr/bin/python3 -I "$DIR/tommy.py" selftest | tail -1
  run "$HERMES" tuned-health run --unit tommy --no-alert
fi

say "Done"
cat <<TXT
The owner now sends the assistant a private Teams message to start. From there the owner sets who else
may talk to it, in plain words or with /help. Everyone else starts with no access to the owner's tools.
After the owner's Hermes connectors change:  $HPY $DIR/tools_sync.py  then  hermes gateway restart
TXT
