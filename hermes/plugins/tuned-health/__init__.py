"""tuned-health: tells you whether Hermes's plugins and connectors are working.

    /health            the latest result, in chat
    /health run        check again now (no model calls)
    /health full       also sends each model one tiny message
    /health fix        have Hermes repair whatever is failing
    hermes tuned-health run [--full] [--unit NAME] [--json] [--no-alert]

The work is done by runner.py, which runs every self-test (a health.py in each plugin folder,
the connector checks in checks/, and anything listed in ~/.hermes/tuned-health/units.json) in
its own process. This file only gives the runner a front door inside Hermes.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from . import runner

logger = logging.getLogger("tuned-health")

PLUGIN_DIR = Path(__file__).resolve().parent
RUNNER = PLUGIN_DIR / "runner.py"
STALE_AFTER_HOURS = 26

REPAIR_PROMPT = (
    "Repair the Hermes plugins that are failing their health check. Load the skill "
    "tuned-health:repair-plugin and follow it. The latest results are in "
    "~/.hermes/plugin-data/tuned-health/status.json, and there is one brief per failing unit in "
    "~/.hermes/plugin-data/tuned-health/repairs/."
)


def _status():
    data = runner.read_json(runner.STATUS_FILE, None)
    return data if isinstance(data, dict) and isinstance(data.get("units"), list) else None


def _failing(status):
    return [u["name"] for u in (status or {}).get("units", []) if u.get("status") == "fail"]


def _run(mode, trigger, units=None, no_alert=False, as_json=False, timeout=900):
    """Run the checks in a separate process and return (exit code, stdout, stderr)."""
    argv = [sys.executable, "-I", str(RUNNER), "--mode", mode, "--trigger", trigger]
    for unit in units or []:
        argv += ["--unit", unit]
    if no_alert:
        argv.append("--no-alert")
    if as_json:
        argv.append("--json")
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return done.returncode, done.stdout, done.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"the check did not finish within {timeout}s"


def _summary(status, chat=True):
    if status is None:
        return "No health check has run yet. Send `/health run` to run one now."
    lines = runner.summary_lines(status, chat=chat)
    age_hours = (time.time() - float(status.get("epoch") or 0)) / 3600
    if age_hours > STALE_AFTER_HOURS:
        lines.insert(2, f"This result is {int(age_hours)} hours old. Send `/health run` for a fresh one.")
    if _failing(status):
        lines += ["", "Send `/health fix` and I will repair what is failing."]
    undelivered = (status.get("alert") or {}).get("errors")
    if undelivered:
        lines += ["", "The alert for this could not be delivered: " + "; ".join(undelivered)]
    return "\n".join(lines)


# --------------------------------------------------------------------------- chat


def _cmd_health(raw_args: str = "", *, platform: str = "", **kwargs):
    arg = (raw_args or "").strip().lower()
    if arg == "ping":
        return f"tuned-health ok, pid {os.getpid()}"
    if arg in ("run", "quick", "full", "check"):
        mode = "full" if arg == "full" else "quick"
        code, out, err = _run(mode, f"chat:{platform or 'local'}", no_alert=True)
        if code not in (0, 1):
            return f"The health check could not run: {(err or out).strip()[-600:]}"
        return _summary(_status())
    if arg.split(" ", 1)[0] == "fix":
        status = _status()
        if not _failing(status):
            return "Nothing is failing, so there is nothing to repair."
        # In a messaging chat the hook below turns /health fix into a request before it gets here.
        return "To repair what is failing, send me this as a normal message:\n\n" + REPAIR_PROMPT
    if arg in ("", "status"):
        return _summary(_status())
    return "Use `/health`, `/health run`, `/health full` or `/health fix`."


def _pre_gateway_dispatch(event=None, **kwargs):
    """Turn "/health fix [unit]" into a plain request, so the agent does the repair."""
    try:
        text = str(getattr(event, "text", "") or "").strip()
        parts = text.split()
        if len(parts) < 2 or parts[0].lower() != "/health" or parts[1].lower() != "fix":
            return None
        failing = _failing(_status())
        if not failing:
            return None  # /health fix then answers "nothing is failing"
        wanted = [u for u in parts[2:] if u in failing]
        only = f" Repair only: {', '.join(wanted)}." if wanted else f" Failing now: {', '.join(failing)}."
        return {"action": "rewrite", "text": REPAIR_PROMPT + only}
    except Exception as exc:
        logger.warning("tuned-health: /health fix not rewritten: %s", exc)
        return None


# --------------------------------------------------------------------------- terminal


def _cli_setup(subparser):
    subs = subparser.add_subparsers(dest="tuned_health_command")
    run_parser = subs.add_parser("run", help="Run the checks now")
    run_parser.add_argument("--full", action="store_true", help="also send each model one tiny message")
    run_parser.add_argument("--unit", action="append", help="only this unit (repeatable)")
    run_parser.add_argument("--json", action="store_true", help="print the result as JSON")
    run_parser.add_argument("--no-alert", action="store_true", help="never send a message for this run")
    subs.add_parser("status", help="Show the latest result")
    subs.add_parser("list", help="List everything that is checked")
    subparser.set_defaults(func=_cli)


def _cli(args):
    command = getattr(args, "tuned_health_command", None)
    if command == "run":
        code, out, err = _run("full" if args.full else "quick", "terminal", units=args.unit,
                              no_alert=args.no_alert, as_json=args.json)
        sys.stdout.write(out)
        sys.stderr.write(err)
        sys.exit(code)
    if command == "list":
        for unit in runner.discover_units():
            print(f"{unit['name']:24} {unit['script']}")
        return
    status = _status()
    if getattr(args, "json", False):
        print(json.dumps(status, indent=1))
    else:
        print(_summary(status, chat=False))


def register(ctx):
    ctx.register_command("health", _cmd_health, args_hint="[run|full|fix]",
                         description="Show whether Hermes's plugins and connectors are working")
    ctx.register_cli_command(name="tuned-health", help="Check Hermes's plugins and connectors",
                             setup_fn=_cli_setup, handler_fn=_cli)
    ctx.register_hook("pre_gateway_dispatch", _pre_gateway_dispatch)
    skills_dir = PLUGIN_DIR / "skills"
    for child in sorted(skills_dir.iterdir()) if skills_dir.is_dir() else []:
        if (child / "SKILL.md").is_file():
            ctx.register_skill(child.name, child / "SKILL.md")
