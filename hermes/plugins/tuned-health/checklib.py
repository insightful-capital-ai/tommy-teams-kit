"""Helper for writing a health.py self-test. Standard library only.

A health.py is a small script that tuned-health runs in its own process. It prints one JSON
object describing the checks it ran. Minimal example:

    import os, sys
    sys.path.insert(0, os.environ.get("TUNED_HEALTH_LIB") or
                    os.path.expanduser("~/.hermes/plugins/tuned-health"))
    from checklib import Report

    report = Report("my-plugin", "What it is, in plain words", connector="teams")

    @report.check("files", "Its files are in place")
    def _():
        assert os.path.exists("..."), "missing ..."
        return "3 files"            # optional detail shown next to the pass

    report.finish()

Inside a check: return (optionally a short detail) to pass, `raise Skip("why")` when the check
cannot run here, `raise Warn("what")` for something worth a look that is not a failure, and
let an assert or any exception fail it. Give `fix=` a one-line pointer for whoever repairs it.

Options on @report.check:
    live=True   needs the running gateway; skipped when the gateway is down
    full=True   only runs in full mode (after a Hermes update, or on request): use for checks
                that make a real model call or take more than a few seconds
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

LIB_DIR = Path(__file__).resolve().parent
HERMES_HOME = LIB_DIR.parent.parent  # ~/.hermes
HERMES_SOURCE = HERMES_HOME / "hermes-agent"
WORK_DIR = HERMES_HOME / "plugin-data" / "tuned-health" / "work"   # where health checks run hermes
STATUSES = ("pass", "warn", "fail", "skip")
NOISE = ("Command helper:", "session_id:")


class Skip(Exception):
    """The check could not run here. Not a failure."""


class Warn(Exception):
    """Worth a look, but not broken."""


def mode():
    return "full" if os.environ.get("TUNED_HEALTH_MODE", "quick").lower() == "full" else "quick"


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def gateway_state():
    """What the gateway last wrote about itself, or {} when there is nothing."""
    data = read_json(HERMES_HOME / "gateway_state.json", {})
    return data if isinstance(data, dict) else {}


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def gateway_pid():
    """The running gateway's process id, or None."""
    state = gateway_state()
    pid = state.get("pid")
    if state.get("gateway_state") == "running" and pid_alive(pid):
        return int(pid)
    return None


def hermes_bin():
    for candidate in (os.environ.get("TUNED_HEALTH_HERMES"), str(Path.home() / ".local/bin/hermes"),
                      str(HERMES_SOURCE / ".hermes/bin/hermes")):
        if candidate and os.access(candidate, os.X_OK):
            return candidate
    raise Skip("the hermes command was not found")


def run_hermes(args, timeout=60, stdin_text=None):
    """Run `hermes <args>` away from any project folder. Returns (exit code, stdout, stderr).

    The folder is a fixed one: Hermes remembers the folder a conversation started in and refuses
    to continue it once that folder is gone, so a throwaway folder breaks any named conversation.
    """
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    try:
        done = subprocess.run([hermes_bin()] + list(args), cwd=str(WORK_DIR), capture_output=True, text=True,
                              timeout=timeout, input=stdin_text if stdin_text is not None else "")
    except subprocess.TimeoutExpired:
        return 124, "", f"no answer within {timeout}s"
    return done.returncode, done.stdout, done.stderr


def clean(text):
    """Command output without the lines Hermes adds around it."""
    lines = [ln for ln in (text or "").splitlines() if ln.strip() and not ln.strip().startswith(NOISE)]
    return "\n".join(lines).strip()


def gateway_command(text, timeout=60):
    """Send one slash command to the running gateway, as a local chat. No model is called."""
    if not text.startswith("/"):
        raise ValueError("gateway_command is for slash commands only")
    code, out, err = run_hermes(["chat", "-Q", "--oneshot", "-t", "", "--max-turns", "1", "-q", text], timeout)
    return code, clean(out), clean(err)


def result_event(output):
    """The final event of a `hermes chat --format stream-json` run, or {}."""
    for line in reversed((output or "").splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            return event
    return {}


def result_text(output):
    """What Hermes answered in a stream-json run (its error, if it gave one instead)."""
    event = result_event(output)
    return str(event.get("text") or event.get("error") or "")


def session_says(name, command, pattern, profile=None, timeout=60):
    """Ask Hermes about a named conversation with one of its own slash commands (no model call).

    Returns the regex match on the answer, or None when the conversation does not exist or Hermes
    said nothing. Used to confirm what a conversation is really running on: Hermes keeps a
    conversation on the model and effort it started with, whatever a later call asks for.
    """
    import re
    args = (["-p", profile] if profile else []) + ["chat", "--oneshot", "--format", "stream-json",
                                                    "--continue", name, "-q", command]
    code, out, _ = run_hermes(args, timeout)
    return re.search(pattern, str(result_event(out).get("text") or ""))


def session_model(name, profile=None):
    """(model, provider) a named conversation is really on, from Hermes's own /status, or None."""
    match = session_says(name, "/status", r"\*\*Model:\*\*\s*`([^`]+)`\s*\(([^)]+)\)", profile)
    return (match.group(1), match.group(2)) if match else None


class Report:
    def __init__(self, unit, label, connector="", kind="plugin", files=None):
        self.unit, self.label, self.connector, self.kind = unit, label, connector, kind
        self.files = [str(f) for f in (files or [])]
        self.checks = []
        self._gateway_up = None

    def _gateway_running(self):
        if self._gateway_up is None:
            self._gateway_up = gateway_pid() is not None
        return self._gateway_up

    def add(self, check_id, title, status, detail="", fix="", trace=""):
        assert status in STATUSES, status
        entry = {"id": check_id, "title": title, "status": status, "detail": str(detail or "")[:1500]}
        if fix:
            entry["fix"] = fix
        if trace:
            entry["trace"] = trace[-3000:]
        self.checks.append(entry)
        return entry

    def check(self, check_id, title, fix="", live=False, full=False):
        def decorate(fn):
            started = time.time()
            if full and mode() != "full":
                entry = self.add(check_id, title, "skip", "runs in the full check only")
            elif live and not self._gateway_running():
                entry = self.add(check_id, title, "skip", "the gateway is not running")
            else:
                try:
                    entry = self.add(check_id, title, "pass", fn() or "")
                except Skip as exc:
                    entry = self.add(check_id, title, "skip", str(exc))
                except Warn as exc:
                    entry = self.add(check_id, title, "warn", str(exc), fix)
                except AssertionError as exc:
                    entry = self.add(check_id, title, "fail", str(exc) or "assertion failed", fix,
                                     "" if str(exc) else traceback.format_exc())
                except Exception as exc:
                    entry = self.add(check_id, title, "fail", f"{type(exc).__name__}: {exc}", fix,
                                     traceback.format_exc())
            entry["seconds"] = round(time.time() - started, 2)
            return fn
        return decorate

    def as_dict(self):
        return {"unit": self.unit, "label": self.label, "connector": self.connector, "kind": self.kind,
                "files": self.files, "mode": mode(), "checks": self.checks}

    def finish(self):
        sys.stdout.write("\n" + json.dumps(self.as_dict()) + "\n")
        sys.stdout.flush()
        sys.exit(0)
