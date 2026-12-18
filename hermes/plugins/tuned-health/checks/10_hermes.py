"""Hermes itself: is the gateway up, and is it loading our plugins?"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, os.environ.get("TUNED_HEALTH_LIB") or str(Path(__file__).resolve().parent.parent))

from checklib import (HERMES_HOME, HERMES_SOURCE, Report, Skip, Warn, gateway_command,  # noqa: E402
                      gateway_pid, gateway_state)

HOOK_DIR = HERMES_HOME / "hooks" / "tuned-health"
report = Report("hermes", "Hermes itself (gateway and plugin loading)", kind="connector",
                files=[HERMES_HOME / "config.yaml", HERMES_HOME / "logs" / "gateway.error.log"])


def our_plugins():
    """Plugins under ~/.hermes/plugins that have Python Hermes must load (a plugin.yaml)."""
    root = HERMES_HOME / "plugins"
    return sorted(p.name for p in root.iterdir() if p.name.startswith("tuned-") and (p / "plugin.yaml").is_file())


@report.check("environment", "Self-tests can run inside Hermes's own Python",
              fix="`hermes --print-runtime-command` should print the interpreter Hermes uses. If Hermes "
                  "changed how it starts, update BOOTSTRAP and hermes_python() in tuned-health/runner.py.")
def _environment():
    import hermes_constants
    assert Path(hermes_constants.get_hermes_home()).is_dir(), "Hermes home folder not found"
    return f"Python {sys.version.split()[0]}"


@report.check("gateway", "The gateway is running",
              fix="Start it with `hermes gateway start`. If it will not stay up, read "
                  "~/.hermes/logs/gateway.error.log.")
def _gateway():
    state = gateway_state()
    pid = gateway_pid()
    assert pid, f"not running (last recorded state: {state.get('gateway_state') or 'none'}, " \
                f"exit reason: {state.get('exit_reason') or 'none'})"
    return f"pid {pid}, Hermes v{state.get('code_version', '?')}"


@report.check("code-matches", "The gateway is running the code that is on disk", live=True,
              fix="Hermes was updated but the gateway is still running the old code. Run "
                  "`hermes gateway restart` at a quiet moment.")
def _code_matches():
    state = gateway_state()
    running = str(state.get("code_sha") or "")
    head = HERMES_SOURCE / ".git" / "HEAD"
    if not running or not head.is_file():
        raise Skip("the code revision could not be read")
    ref = head.read_text(encoding="utf-8").strip()
    on_disk = ref
    if ref.startswith("ref:"):
        ref_file = HERMES_SOURCE / ".git" / ref.split(None, 1)[1]
        if not ref_file.is_file():
            raise Skip("the checked-out revision could not be read")
        on_disk = ref_file.read_text(encoding="utf-8").strip()
    if not on_disk.startswith(running[:12]) and not running.startswith(on_disk[:12]):
        raise Warn(f"the gateway runs {running[:8]} but the code on disk is {on_disk[:8]}; restart the gateway")
    if state.get("restart_requested"):
        raise Warn("a gateway restart has been requested and has not happened yet")
    return running[:8]


@report.check("plugins-enabled", "Our plugins are switched on in the config",
              fix="Run `hermes plugins enable <name>` for each one named, then `hermes gateway restart`.")
def _enabled():
    import yaml
    config = yaml.safe_load((HERMES_HOME / "config.yaml").read_text(encoding="utf-8")) or {}
    plugins = config.get("plugins") or {}
    enabled = set(plugins.get("enabled") or [])
    disabled = set(plugins.get("disabled") or [])
    names = our_plugins()
    off = [n for n in names if n not in enabled or n in disabled]
    assert not off, "not enabled: " + ", ".join(off)
    return ", ".join(names) or "none"


@report.check("health-loaded", "The running gateway has loaded tuned-health", live=True,
              fix="tuned-health passed its own files check but the gateway does not answer /health. "
                  "Look for 'tuned-health' in ~/.hermes/logs/gateway.error.log; a plugin that fails to "
                  "load is logged there with the reason. Then `hermes gateway restart`.")
def _health_loaded():
    code, out, err = gateway_command("/health ping")
    assert code == 0, f"hermes chat exited {code}: {err or out}"[:400]
    assert "tuned-health ok" in out, f"/health ping answered: {out[:300] or 'nothing'}"
    pid = gateway_pid()
    assert f"pid {pid}" in out, f"/health answered from another process ({out[:80]}), not gateway pid {pid}"
    return "answered from the running gateway"


@report.check("startup-hook", "The check that runs at every gateway start is installed",
              fix="Copy tuned-health/startup-hook/HOOK.yaml and handler.py to ~/.hermes/hooks/tuned-health/ "
                  "and restart the gateway. Without it, updates are only checked when someone asks.")
def _startup_hook():
    missing = [name for name in ("HOOK.yaml", "handler.py") if not (HOOK_DIR / name).is_file()]
    if missing:
        raise Warn(f"{HOOK_DIR} is missing {', '.join(missing)}")
    return str(HOOK_DIR)


report.finish()
