"""The Teams connector (the Hermes bot in Microsoft Teams)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, os.environ.get("TUNED_HEALTH_LIB") or str(Path(__file__).resolve().parent.parent))

from checklib import HERMES_HOME, HERMES_SOURCE, Report, Skip, Warn, gateway_state  # noqa: E402

NEEDED = ("TEAMS_CLIENT_ID", "TEAMS_CLIENT_SECRET", "TEAMS_TENANT_ID")
report = Report("teams", "Teams connector (the Hermes bot)", connector="teams", kind="connector",
                files=[HERMES_SOURCE / "plugins" / "platforms" / "teams" / "adapter.py",
                       HERMES_HOME / "logs" / "gateway.log"])


def env_names():
    """Names (never values) of the settings present in ~/.hermes/.env."""
    names = set()
    try:
        for line in (HERMES_HOME / ".env").read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                name, value = line.split("=", 1)
                if value.strip().strip("'\""):
                    names.add(name.replace("export ", "").strip())
    except OSError:
        pass
    return names


def teams_state():
    return (gateway_state().get("platforms") or {}).get("teams") or {}


def fetch(url, timeout=8):
    request = urllib.request.Request(url, headers={"User-Agent": "tuned-health"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, response.read(200).decode("utf-8", "replace")


@report.check("configured", "Teams sign-in details are set",
              fix="Run `hermes setup` (or the dashboard's Keys page) and fill in the Teams values it names.")
def _configured():
    present = env_names() | {n for n in NEEDED if os.environ.get(n)}
    missing = [n for n in NEEDED if n not in present]
    assert not missing, "missing: " + ", ".join(missing)
    return "client id, secret and tenant are set"


@report.check("connected", "Teams is connected in the running gateway", live=True,
              fix="Read the Teams lines in ~/.hermes/logs/gateway.error.log. `/platforms` in a Hermes chat "
                  "shows the same state and can resume a paused platform.")
def _connected():
    state = teams_state()
    assert state, "the gateway does not list Teams at all"
    assert state.get("state") == "connected", (
        f"state is {state.get('state')!r}: {state.get('error_message') or state.get('error_code') or 'no reason given'}")
    if state.get("needs_attention"):
        raise Warn("connected, but Hermes marked Teams as needing attention")
    return "connected"


@report.check("listening", "The Teams webhook answers on this Mac", live=True,
              fix="The gateway says Teams is connected but nothing answers on its port. Check TEAMS_PORT "
                  "and whether another program took the port, then restart the gateway.")
def _listening():
    base = str(teams_state().get("listener_base") or "http://127.0.0.1:3978").rstrip("/")
    try:
        status, body = fetch(base + "/health")
    except (urllib.error.URLError, OSError) as exc:
        raise AssertionError(f"{base}/health did not answer: {exc}")
    assert status == 200 and "ok" in body.lower(), f"{base}/health answered {status}: {body[:80]}"
    return base


@report.check("reachable", "The public address forwards to the webhook", live=True, full=True,
              fix="Teams messages arrive through the public Tailscale Funnel on port 443. Run "
                  "`tailscale funnel status`; it should forward to the Teams port (see the note in "
                  "~/.hermes/tailscale-serve.bak.json for the earlier setup).")
def _reachable():
    tailscale = shutil.which("tailscale") or next(
        (p for p in ("/usr/local/bin/tailscale", "/opt/homebrew/bin/tailscale",
                     "/Applications/Tailscale.app/Contents/MacOS/Tailscale") if os.access(p, os.X_OK)), None)
    if not tailscale:
        raise Skip("the tailscale command was not found")
    try:
        done = subprocess.run([tailscale, "status", "--json"], capture_output=True, text=True, timeout=15)
        name = (json.loads(done.stdout).get("Self") or {}).get("DNSName", "").rstrip(".")
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise Skip(f"could not ask tailscale for this Mac's name ({exc})")
    if not name:
        raise Skip("tailscale did not report a name for this Mac")
    try:
        status, body = fetch(f"https://{name}/health", timeout=15)
    except (urllib.error.URLError, OSError) as exc:
        raise AssertionError(f"https://{name}/health did not answer: {exc}")
    assert status == 200 and "ok" in body.lower(), f"https://{name}/health answered {status}: {body[:80]}"
    return f"https://{name}"


report.finish()
