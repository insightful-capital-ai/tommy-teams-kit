#!/usr/bin/env bash
# setup.sh: put an assistant like Tommy on this Mac, for any Microsoft 365 account and any owner.
#
#   ./setup.sh              ask for the details, then run every step. Run it again after a stop: it keeps
#                           the saved details and skips the sign-ins that are already done
#   ./setup.sh --dry-run    show what each step would do and change nothing
#   ./setup.sh <step>       run one step again: files | plugins | connect | login | profiles | voice | service | check
#   Answers can be given ahead of time as SETUP_<config key>=value, e.g. SETUP_tommy_upn=robin@contoso.com
#
# Run it as the Mac user who owns Hermes, logged in at that Mac (not with sudo, not from another account).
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
    files|plugins|connect|profiles|login|voice|service|check|all) STEP="$a" ;;
    -h|--help) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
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
  if [[ -t 0 && $SAVED -eq 0 ]]; then read -r -p "$2${cur:+ [$cur]}: " ans || true; fi
  printf '%s' "${ans:-$cur}"
}

HERMES="$(command -v hermes || true)"; [[ -n "$HERMES" ]] || HERMES="$HOME/.local/bin/hermes"
[[ "$(uname)" == "Darwin" ]] || fail "This script is for macOS (it installs a launchd service)."
[[ -x "$HERMES" ]] || fail "Hermes was not found. Install Hermes first."
[[ -x /usr/bin/python3 ]] || fail "/usr/bin/python3 is missing. Install Apple's command line tools: xcode-select --install"
[[ $EUID -ne 0 ]] || fail "Run this as the Mac user who owns Hermes, not with sudo."
# The Python Hermes itself runs on (asked from Hermes, since the place has moved between versions).
# tools_sync.py finds Hermes' packages by itself, so the Mac's own Python is a good enough last resort.
HPY="$("$HERMES" --print-runtime-command 2>/dev/null | /usr/bin/python3 -I -c 'import json, os, sys
for line in sys.stdin:
    line = line.strip()
    if line.startswith("["):
        try:
            argv = json.loads(line)
        except ValueError:
            continue
        if argv and os.access(argv[0], os.X_OK):
            print(argv[0]); break' 2>/dev/null || true)"
[[ -x "$HPY" ]] || HPY="$(ls -d "$HERMES_HOME_DIR"/tools/python-*/bin/python3 2>/dev/null | sort | tail -1 || true)"
[[ -x "$HPY" ]] || HPY=/usr/bin/python3
key_for() { printf 'ms365_%s' "$(printf '%s' "${1%@*}" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9_' '_')"; }
# The owner's own Microsoft 365 connector in Hermes, read from the Hermes config: the entry pinned to
# the owner's address, else ms365_<owner>, else the only other ms365 entry.
owner_connector() { /usr/bin/python3 -I - "$HERMES_HOME_DIR/config.yaml" "$1" "$2" <<'PY' 2>/dev/null || true
import re, sys
path, owner, own = sys.argv[1], sys.argv[2].lower(), sys.argv[3]
found, key, inside = {}, None, False
for line in open(path, encoding="utf-8", errors="replace"):
    if re.match(r"^\S", line):
        inside, key = line.startswith("mcp_servers:"), None
    elif inside:
        m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if m:
            key = m.group(1) if m.group(1).lower().startswith("ms365") and m.group(1) != own else None
            if key:
                found[key] = ""
        elif key and "MS365_MCP_EXPECTED_USERNAME" in line:
            found[key] = line.split(":", 1)[1].strip().strip("\"'").lower()
want = "ms365_" + re.sub(r"[^a-z0-9_]", "_", owner.split("@")[0])
pinned = [k for k, v in found.items() if v == owner]
print(pinned[0] if pinned else want if want in found else list(found)[0] if len(found) == 1 else "ms365" if "ms365" in found else "")
PY
}

# ---------------------------------------------------------------- 1. files and settings
SAVED=0   # 1 = a full run found complete settings from an earlier run, so it does not ask again
if [[ "$STEP" == "all" && -n "$(cfg tommy_upn)" && -n "$(cfg owner_upn)" && -n "$(cfg tenant_id)" && -n "$(cfg client_id)" ]]; then SAVED=1; fi
if want files; then
  say "1. Files and settings ($DIR)"
  [[ $SAVED -eq 0 ]] || echo "   keeping the saved settings for $(cfg tommy_upn) (to change them: ./setup.sh files)"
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
    OWNER_MS="$(ask owner_ms365 "The owner's own Microsoft 365 connector in Hermes (leave empty if none)" "$(owner_connector "$OWNER_UPN" "$(key_for "$BOT_UPN")")")"
  fi
  for v in BOT_UPN OWNER_UPN OWNER_NAME BOT_NAME TENANT CLIENT; do
    [[ -n "${!v}" ]] || fail "$v is needed. Run this in Terminal so it can ask, or answer ahead with SETUP_<key>=value."
  done
  [[ "$BOT_UPN" == *@*.* && "$OWNER_UPN" == *@*.* ]] || fail "Give both accounts as full addresses."
  if [[ $DRY -eq 1 ]]; then
    echo "   would copy the watcher into $DIR and write config.json for $BOT_NAME ($BOT_UPN), working for $OWNER_NAME ($OWNER_UPN)"
    echo "   the owner's own Microsoft 365 connector: ${OWNER_MS:-none found}"
  else
    mkdir -p "$DIR/templates" "$DIR/logs"; chmod 700 "$DIR"
    cp "$REPO"/tommy-teams/*.py "$DIR/"
    cp "$REPO"/tommy-teams/templates/* "$DIR/templates/"
    [[ -e "$DIR/lines.json" ]] || cp "$REPO/tommy-teams/lines.json" "$DIR/"
    BOT_UPN="$BOT_UPN" OWNER_UPN="$OWNER_UPN" OWNER_FULL="$OWNER_FULL" OWNER_NAME="$OWNER_NAME" BOT_FULL="$BOT_FULL" \
    BOT_NAME="$BOT_NAME" ORG="$ORG" TENANT="$TENANT" CLIENT="$CLIENT" LABEL="$LABEL" HERMES="$HERMES" OWNER_MS="$OWNER_MS" \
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
            "hermes_bin": e["HERMES"], "owner_ms365": e["OWNER_MS"] or "ms365", "own_tools": "ms365_" + re.sub(r"[^a-z0-9]", "_", e["BOT_UPN"].split("@")[0].lower())})
cfg.setdefault("names", names)
json.dump(cfg, open(path, "w"), indent=2)
PY
    chmod 600 "$DIR/config.json"
    echo "   wrote $DIR/config.json (the owner's own Microsoft 365 connector: ${OWNER_MS:-none found, set to ms365})"
  fi
fi

[[ -f "$DIR/config.json" || $DRY -eq 1 ]] || fail "No $DIR/config.json yet. Run: ./setup.sh files"
BOT_UPN="${BOT_UPN:-$(cfg tommy_upn)}"; LABEL="${LABEL:-$(cfg service_label)}"; LABEL="${LABEL:-com.tommy-teams.watcher}"
export MS365_TENANT_ID="${TENANT:-$(cfg tenant_id)}" MS365_CLIENT_ID="${CLIENT:-$(cfg client_id)}"
OWN="$(cfg own_tools)"; [[ -n "$OWN" || -z "$BOT_UPN" ]] || OWN="$(key_for "$BOT_UPN")"; GUEST="$(cfg guest_profile)"; RO="$(cfg ro_profile)"; RW="$(cfg rw_profile)"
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
  LISTED="$("$HERMES" mcp list 2>/dev/null || true)"
  if [[ -n "$OWN" ]] && grep -qw -- "$OWN" <<<"$LISTED"; then
    echo "   $OWN is already connected. To sign in again: bash microsoft/ms365-setup.sh --user $BOT_UPN --login-only"
  else
    run bash "$REPO/microsoft/ms365-add-account.sh" "$BOT_UPN"
  fi
fi

# ---------------------------------------------------------------- 4. the Teams sign-in
if want login; then
  say "4. Sign the watcher in to Teams as $BOT_UPN (second sign-in, same kind of code)"
  echo "   Straight after the first one, so the browser is usually still signed in and only wants the code."
  if [[ -f "$DIR/token.json" && "$STEP" == "all" ]]; then echo "   already signed in (to redo it: ./setup.sh login)"
  else run /usr/bin/python3 -I "$DIR/tommy.py" login; fi
  run /usr/bin/python3 -I "$DIR/tommy.py" whoami
fi

# ---------------------------------------------------------------- 5. the limited Hermes profiles
if want profiles; then
  say "5. Hermes profiles for other people ($GUEST, $RO, $RW)"
  for p in "$GUEST" "$RO" "$RW"; do
    [[ -d "$HERMES_HOME_DIR/profiles/$p" ]] || run "$HERMES" profile create "$p" --no-skills --no-alias
  done
  # Hermes' Python first; the Mac's own if that one cannot run it (tools_sync.py finds Hermes' packages itself).
  run "$HPY" "$DIR/tools_sync.py" || run /usr/bin/python3 "$DIR/tools_sync.py" \
    || fail "The profiles could not be filled (see the message above). They exist but are empty; fix that, then: ./setup.sh profiles"
  run "$HERMES" gateway restart
  echo "   The gateway can take over a minute to come back."
fi

# ---------------------------------------------------------------- 6. voice messages
# Teams voice messages are transcribed on this Mac by Hermes' own speech-to-text. This step tests it with a spoken
# sample; if that fails it switches speech-to-text on and installs Local Whisper (free, runs here, no account),
# then tests again. A cloud provider the owner already chose in Hermes is left as it is.
voice_test() { (cd "$HOME" && "$HPY" -I "$DIR/transcribe.py" --selftest 2>&1); }
voice_said() { sed -n 's/^TOMMY_STT //p' <<<"$1" | /usr/bin/python3 -I -c 'import json,sys,textwrap; r=json.load(sys.stdin); print(textwrap.fill(("heard \""+r["transcript"]+"\" ("+str(r.get("provider"))+")") if r.get("success") else (r.get("error") or ""), 100, initial_indent="   ", subsequent_indent="   "))' 2>/dev/null || tail -5 <<<"$1" | sed 's/^/   /'; }
if want voice; then
  say "6. Voice messages (Hermes' speech-to-text)"
  echo "   Speaks a short test sentence with the Mac's own voice and checks Hermes writes it back."
  if [[ $DRY -eq 1 ]]; then
    echo "   would run: $HPY -I $DIR/transcribe.py --selftest"
    echo "   and if that fails: $HERMES config set stt.enabled true; $HERMES config set stt.provider local (only if no provider is chosen);"
    echo "                      $HERMES pm install --extra stt-whisper; then test again"
  elif OUT="$(voice_test)"; then
    echo "   works:"; voice_said "$OUT"
  else
    PROVIDER="$("$HERMES" config get stt.provider 2>/dev/null | tail -1 | tr -d '[:space:]"' || true)"
    [[ "$PROVIDER" =~ ^[a-z_]+$ ]] || PROVIDER=""          # "Config key not set: ..." means none chosen
    case "$PROVIDER" in ""|none|null|auto|local) PROVIDER=local ;; esac
    echo "   Not working yet. Switching on speech-to-text ($PROVIDER)."
    "$HERMES" config set stt.enabled true >/dev/null || echo "   could not set stt.enabled (set it to true in ~/.hermes/config.yaml)"
    if [[ "$PROVIDER" == local ]]; then
      "$HERMES" config set stt.provider local >/dev/null || true
      echo "   Installing Local Whisper into Hermes (free, runs on this Mac; the model, about 150 MB, downloads on first use)."
      "$HERMES" pm install --extra stt-whisper 2>&1 | tail -3 | sed 's/^/   /' || true
    else
      echo "   Hermes is set to the $PROVIDER provider: leaving that as it is. Check its key is in ~/.hermes/.env."
    fi
    if OUT="$(voice_test)"; then
      echo "   works now:"; voice_said "$OUT"
    else
      echo "   Voice messages will NOT be transcribed yet (everything else still works):"
      voice_said "$OUT"
      echo "   When that is fixed: ./setup.sh voice"
    fi
  fi
fi

# ---------------------------------------------------------------- 7. the background service
if want service; then
  say "7. Background service ($LABEL)"
  PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
  if [[ $DRY -eq 1 ]]; then echo "   would write $PLIST and start it"; else
    launchctl print "gui/$(id -u)" >/dev/null 2>&1 || fail "This Mac user has no desktop session. Log in to the Mac as $(id -un) and run: ./setup.sh service"
    sed -e "s|__HOME__|$HOME|g" -e "s|__DIR__|$DIR|g" -e "s|__LABEL__|$LABEL|g" -e "s|__LANG__|${LANG:-en_US.UTF-8}|g" \
      "$DIR/templates/watcher.plist.template" > "$PLIST"
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "   started. Log: $DIR/logs/tommy.log"
  fi
fi

# ---------------------------------------------------------------- 8. checks
if want check; then
  say "8. Checks"
  run /usr/bin/python3 -I "$DIR/tommy.py" selftest | tail -1
  run "$HERMES" tuned-health run --unit tommy --no-alert
fi

say "Done"
cat <<TXT
The owner now sends the assistant a private Teams message to start. From there the owner sets who else
may talk to it, in plain words or with /help. Everyone else starts with no access to the owner's tools.
After the owner's Hermes connectors change:  ./setup.sh profiles   (rebuilds the profiles and restarts the gateway)
TXT
