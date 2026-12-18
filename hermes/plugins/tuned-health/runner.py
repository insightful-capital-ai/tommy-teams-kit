#!/usr/bin/env python3
"""tuned-health runner: run every self-test, write the result, alert on failures.

Standard library only, and it imports nothing from Hermes, so it still runs (and can say
what broke) when a Hermes update has broken plugin loading. Each self-test runs in its own
process, so one broken test cannot take the others down.

    python3 -I runner.py                 quick check (no model calls)
    python3 -I runner.py --mode full     also makes one tiny call per model login
    python3 -I runner.py --mode auto     full if Hermes changed since the last full pass
    python3 -I runner.py --unit tuned-teams --json --no-alert

Results:  ~/.hermes/plugin-data/tuned-health/status.json      latest result
          ~/.hermes/plugin-data/tuned-health/repairs/<unit>.md  one brief per failing unit
          ~/.hermes/plugin-data/tuned-health/history.jsonl     one line per run
Settings: ~/.hermes/tuned-health/settings.json  (alerts)
          ~/.hermes/tuned-health/units.json     (self-tests that live outside ~/.hermes/plugins)

Exit code: 0 all passing (warnings allowed), 1 something is failing, 2 the runner itself failed.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent
HERMES_HOME = PLUGIN_DIR.parent.parent
HERMES_SOURCE = HERMES_HOME / "hermes-agent"
DATA_DIR = HERMES_HOME / "plugin-data" / "tuned-health"
REPAIRS_DIR = DATA_DIR / "repairs"
STATUS_FILE = DATA_DIR / "status.json"
STATE_FILE = DATA_DIR / "state.json"
HISTORY_FILE = DATA_DIR / "history.jsonl"
LOCK_FILE = DATA_DIR / "run.lock"
SETTINGS_DIR = HERMES_HOME / "tuned-health"
SETTINGS_FILE = SETTINGS_DIR / "settings.json"
UNITS_FILE = SETTINGS_DIR / "units.json"

DEFAULT_SETTINGS = {
    # Where a failure (and the all-clear after it) is sent. Each target is a `hermes send`
    # target: "teams" is the Teams home chat. An empty list means no message is sent.
    "alert_targets": ["teams"],
    "alert_repeat_hours": 24,
    "dashboard_url": "http://127.0.0.1:9119",
}
RANK = {"fail": 3, "warn": 2, "pass": 1, "skip": 0}
TIMEOUTS = {"quick": 180, "full": 420}
HISTORY_KEEP = 500
BOOTSTRAP = (
    "import os, sys, runpy\n"
    "sys.path.insert(0, {source!r}); sys._hermes_pin_default_home = True\n"
    "import hermes_bootstrap\n"
    "os.environ.get('HERMES_HOME') or os.environ.__setitem__('HERMES_HOME', "
    "str(__import__('hermes_constants').get_default_hermes_root()))\n"
    "sys.argv = {argv!r}\n"
    "runpy.run_path({script!r}, run_name='__main__')\n"
)


# --------------------------------------------------------------------------- small helpers


def now_iso():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def settings():
    merged = dict(DEFAULT_SETTINGS)
    user = read_json(SETTINGS_FILE, {})
    if isinstance(user, dict):
        merged.update(user)
    return merged


def hermes_bin():
    for candidate in (str(Path.home() / ".local/bin/hermes"), str(HERMES_SOURCE / ".hermes/bin/hermes")):
        if os.access(candidate, os.X_OK):
            return candidate
    return None


def run(argv, timeout, stdin_text="", env=None):
    with tempfile.TemporaryDirectory(prefix="tuned-health-") as cwd:
        try:
            done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                                  input=stdin_text, env=env)
            return done.returncode, done.stdout, done.stderr
        except subprocess.TimeoutExpired:
            return 124, "", f"no answer within {timeout}s"
        except OSError as exc:
            return 127, "", f"{type(exc).__name__}: {exc}"


# --------------------------------------------------------------------------- Hermes facts


def hermes_python():
    """The interpreter Hermes itself runs on, with a note on how it was found."""
    binary = hermes_bin()
    if binary:
        code, out, _ = run([binary, "--print-runtime-command"], 60)
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("["):
                try:
                    argv = json.loads(line)
                    if argv and os.access(argv[0], os.X_OK):
                        return argv[0], "hermes --print-runtime-command"
                except ValueError:
                    pass
    found = sorted((HERMES_HOME / "tools").glob("python-*/bin/python3"))
    if found:
        return str(found[-1]), "newest ~/.hermes/tools/python-*"
    return None, "not found"


def hermes_identity():
    """Version and code revision of the Hermes that is running (or installed, if it is down)."""
    state = read_json(HERMES_HOME / "gateway_state.json", {}) or {}
    running = state.get("gateway_state") == "running" and pid_alive(state.get("pid"))
    ident = {"version": str(state.get("code_version") or ""), "sha": str(state.get("code_sha") or ""),
             "gateway_running": bool(running), "gateway_pid": state.get("pid") if running else None}
    if not running or not ident["version"]:
        binary = hermes_bin()
        if binary:
            _, out, _ = run([binary, "--version"], 60)
            for line in out.splitlines():
                if "Hermes Agent v" in line:
                    ident["version"] = line.split("Hermes Agent v", 1)[1].split()[0]
                    ident["sha"] = line.strip().split()[-1] if "local" in line else ident["sha"]
    return ident


def same_hermes(a, b):
    return bool(a and b) and a.get("version") == b.get("version") and \
        (a.get("sha") or "")[:12] == (b.get("sha") or "")[:12]


def describe(ident):
    if not ident or not ident.get("version"):
        return "unknown"
    return f"v{ident['version']}" + (f" ({ident['sha'][:8]})" if ident.get("sha") else "")


# --------------------------------------------------------------------------- units


def discover_units():
    """Everything with a self-test: built-in connector checks, plugins, and outside units."""
    units = []
    for script in sorted((PLUGIN_DIR / "checks").glob("*.py")):
        units.append({"name": script.stem.split("_", 1)[-1], "script": str(script), "python": "hermes"})
    plugins_dir = HERMES_HOME / "plugins"
    for plugin in sorted(p for p in plugins_dir.iterdir() if p.is_dir()) if plugins_dir.is_dir() else []:
        if plugin == PLUGIN_DIR:        # its own commands are checked by the hermes unit; this covers its page
            units.append({"name": plugin.name, "script": str(PLUGIN_DIR / "generic" / "dashboard_plugin.py"),
                          "args": [str(plugin)], "python": "hermes"})
            continue
        if (plugin / "health.py").is_file():
            units.append({"name": plugin.name, "script": str(plugin / "health.py"), "python": "hermes"})
        elif plugin.name.startswith("tuned-") and (plugin / "dashboard" / "manifest.json").is_file():
            units.append({"name": plugin.name, "script": str(PLUGIN_DIR / "generic" / "dashboard_plugin.py"),
                          "args": [str(plugin)], "python": "hermes"})
    extra = read_json(UNITS_FILE, {}) or {}
    for entry in extra.get("units", []) if isinstance(extra, dict) else []:
        if isinstance(entry, dict) and entry.get("name") and entry.get("script"):
            units.append({"name": str(entry["name"]), "script": os.path.expanduser(str(entry["script"])),
                          "args": [str(a) for a in entry.get("args", [])],
                          "python": entry.get("python", "hermes")})
    return units


def worst(statuses):
    ranked = [s for s in statuses if s in RANK]
    if not ranked:
        return "skip"
    top = max(ranked, key=lambda s: RANK[s])
    return top if top != "skip" else "skip"


def broken_unit(unit, detail, trace=""):
    return {"unit": unit["name"], "label": unit["name"], "connector": "", "kind": "plugin",
            "files": [unit["script"]],
            "checks": [{"id": "runs", "title": "The self-test runs", "status": "fail",
                        "detail": detail[:1500], "trace": trace[-3000:],
                        "fix": "The self-test itself crashed before it could report. Read the trace, "
                               "fix the import or script it names, then run it again."}]}


def run_unit(unit, mode, python, binary):
    started = time.time()
    script = unit["script"]
    if not os.path.isfile(script):
        report = broken_unit(unit, f"self-test not found: {script}")
    elif python is None:
        report = broken_unit(unit, "Hermes's Python interpreter was not found, so no self-test can run")
    else:
        args = [script] + list(unit.get("args") or [])
        if unit.get("python") == "system":
            argv = [sys.executable, "-I"] + args
        else:
            argv = [python, "-I", "-W", "ignore", "-c",
                    BOOTSTRAP.format(source=str(HERMES_SOURCE), argv=args, script=script)]
        env = dict(os.environ, TUNED_HEALTH_MODE=mode, TUNED_HEALTH_LIB=str(PLUGIN_DIR),
                   TUNED_HEALTH_HERMES=binary or "", TUNED_HEALTH_UNIT=unit["name"],
                   TUNED_HEALTH_SETTINGS=json.dumps(settings()))
        code, out, err = run(argv, TIMEOUTS[mode], env=env)
        report = None
        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith("{") and '"checks"' in line:
                try:
                    report = json.loads(line)
                    break
                except ValueError:
                    continue
        if not isinstance(report, dict) or not isinstance(report.get("checks"), list):
            why = "timed out" if code == 124 else f"exited {code} without a report"
            report = broken_unit(unit, f"the self-test {why}", (err or out).strip())
    report["name"] = unit["name"]
    report["script"] = script
    report["status"] = worst([c.get("status") for c in report["checks"]])
    report["seconds"] = round(time.time() - started, 1)
    return report


# --------------------------------------------------------------------------- outputs


def failing_ids(status):
    return sorted(f"{u['name']}:{c['id']}" for u in status["units"] for c in u["checks"]
                  if c.get("status") == "fail")


def write_repair_briefs(status, previous_full):
    REPAIRS_DIR.mkdir(parents=True, exist_ok=True)
    keep = set()
    hermes_now = describe(status["hermes"])
    for unit in status["units"]:
        failed = [c for c in unit["checks"] if c.get("status") == "fail"]
        if not failed:
            continue
        path = REPAIRS_DIR / f"{unit['name']}.md"
        keep.add(path.name)
        lines = [f"# Repair brief: {unit.get('label') or unit['name']} (`{unit['name']}`)", "",
                 f"Written by tuned-health on {status['generated_at']}. It is rewritten on every run and "
                 "removed once the unit passes again.", "", "## What is failing", ""]
        for check in failed:
            lines += [f"### {check['title']} (`{check['id']}`)", "", f"- What happened: {check.get('detail') or 'no detail'}"]
            if check.get("fix"):
                lines.append(f"- Where to look: {check['fix']}")
            if check.get("trace"):
                lines += ["", "```", check["trace"].strip(), "```"]
            lines.append("")
        others = [c for c in unit["checks"] if c.get("status") != "fail"]
        if others:
            lines += ["## The rest of this unit's checks", ""]
            lines += [f"- {c['status']}: {c['title']}" + (f" ({c['detail']})" if c.get("detail") else "")
                      for c in others]
            lines.append("")
        lines += ["## Hermes", "", f"- Running now: {hermes_now}"]
        if previous_full:
            lines.append(f"- Last full check that passed: {describe(previous_full)} on {previous_full.get('at', 'unknown')}")
            if not same_hermes(previous_full, status["hermes"]):
                lines.append("- Hermes has changed since then. Suspect the update first: compare what this "
                             "unit uses against the current plugin guide.")
        lines += ["", "## Files", ""]
        lines += [f"- {f}" for f in (unit.get("files") or [unit.get("script", "")]) if f]
        lines += ["", "## Rules for the repair", "",
                  "1. Fix the plugin or its settings. Never edit Hermes's own source under `~/.hermes/hermes-agent`.",
                  "2. Use only documented plugin hooks: `~/.hermes/hermes-agent/website/docs/developer-guide/plugins/index.md` "
                  "and `website/docs/user-guide/features/hooks.md`.",
                  "3. If a check is wrong because Hermes moved something harmlessly, fix the check in the unit's `health.py`, "
                  "and say so.",
                  "4. Changes to a plugin's Python only load after `hermes gateway restart`. Ask before restarting if "
                  "someone is mid-conversation.", "",
                  "## Prove the fix", "", "```", f"hermes tuned-health run --unit {unit['name']} --full", "```", ""]
        path.write_text("\n".join(lines), encoding="utf-8")
    for old in REPAIRS_DIR.glob("*.md"):
        if old.name not in keep:
            old.unlink()


def summary_lines(status, chat=False):
    """A short plain-language summary, for the terminal, chat and alerts."""
    icon = {"pass": "✅", "warn": "⚠️", "fail": "❌", "skip": "➖"}
    counts = status["counts"]
    if status["overall"] == "fail":
        head = f"{counts['fail']} thing{'s' if counts['fail'] != 1 else ''} failing"
    elif status["overall"] == "warn":
        head = "working, with warnings"
    else:
        head = "all working"
    bold = "**" if chat else ""
    lines = [f"{bold}Hermes health: {head}{bold}",
             f"{status['mode'].capitalize()} check at {status['generated_at'][11:16]} on "
             f"{status['generated_at'][:10]}, Hermes {describe(status['hermes'])}", ""]
    for unit in status["units"]:
        lines.append(f"{icon.get(unit['status'], '•')} {unit.get('label') or unit['name']}")
        for check in unit["checks"]:
            if check.get("status") in ("fail", "warn"):
                lines.append(f"   {icon[check['status']]} {check['title']}: {check.get('detail') or 'no detail'}")
    if status["hermes"].get("changed"):
        lines += ["", f"Hermes changed since the last full pass (was {describe(status['hermes'].get('previous'))})."]
    return lines


def send_alert(status, state, no_alert):
    """Message people when failures appear or change, and once when they clear."""
    conf = settings()
    targets = [t for t in conf.get("alert_targets") or [] if isinstance(t, str) and t.strip()]
    failing = failing_ids(status)
    last = state.get("alert") or {}
    repeat = float(conf.get("alert_repeat_hours") or 24) * 3600
    result = {"needed": False, "sent": [], "errors": []}
    if failing:
        result["needed"] = failing != last.get("failing") or time.time() - float(last.get("at") or 0) > repeat
        body = summary_lines({**status, "units": [u for u in status["units"] if u["status"] == "fail"]})
        body += ["", "Send /health fix in a chat with Hermes to have it repaired, or open Health on the dashboard."]
    elif last.get("failing"):
        result["needed"] = True
        body = ["Hermes health: all working again", f"Checked at {status['generated_at'][11:16]}, Hermes {describe(status['hermes'])}"]
    else:
        return result
    if not result["needed"] or no_alert or not targets:
        result["skipped"] = "alerts off for this run" if no_alert else ("no alert target set" if not targets else "already sent")
        return result
    binary = hermes_bin()
    for target in targets:
        if not binary:
            result["errors"].append(f"{target}: the hermes command was not found")
            continue
        code, out, err = run([binary, "send", "-t", target, "-q"], 90, stdin_text="\n".join(body))
        if code == 0:
            result["sent"].append(target)
        else:
            result["errors"].append(f"{target}: {(err or out).strip().splitlines()[-1] if (err or out).strip() else 'failed'}"[:300])
    if result["sent"]:
        state["alert"] = {"failing": failing, "at": time.time()}
    return result


# --------------------------------------------------------------------------- main


def acquire_lock():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    held = read_json(LOCK_FILE, {}) or {}
    if pid_alive(held.get("pid")) and time.time() - float(held.get("at") or 0) < 900:
        return False
    write_json(LOCK_FILE, {"pid": os.getpid(), "at": time.time()})
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run Hermes plugin and connector self-tests.")
    parser.add_argument("--mode", choices=("quick", "full", "auto"), default="quick")
    parser.add_argument("--unit", action="append", help="only this unit (repeatable)")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument("--no-alert", action="store_true", help="never send a message for this run")
    parser.add_argument("--delay", type=float, default=0, help="wait this many seconds first")
    parser.add_argument("--trigger", default="manual", help="what started this run (recorded)")
    parser.add_argument("--list", action="store_true", help="list the units and exit")
    args = parser.parse_args(argv)

    units = discover_units()
    if args.list:
        for unit in units:
            print(f"{unit['name']:24} {unit['script']}")
        return 0
    if args.unit:
        wanted = set(args.unit)
        unknown = wanted - {u["name"] for u in units}
        if unknown:
            print(f"unknown unit: {', '.join(sorted(unknown))}. Known: {', '.join(u['name'] for u in units)}",
                  file=sys.stderr)
            return 2
        units = [u for u in units if u["name"] in wanted]
    if args.delay > 0:
        time.sleep(args.delay)
    if not acquire_lock():
        print("another health check is already running", file=sys.stderr)
        return 0
    try:
        state = read_json(STATE_FILE, {}) or {}
        ident = hermes_identity()
        previous_full = state.get("last_full_pass")
        changed = bool(previous_full) and not same_hermes(previous_full, ident)
        mode = args.mode
        if mode == "auto":
            mode = "full" if (changed or not previous_full) else "quick"
        python, python_from = hermes_python()
        binary = hermes_bin()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            reports = list(pool.map(lambda u: run_unit(u, mode, python, binary), units))
        counts = {key: sum(1 for r in reports for c in r["checks"] if c.get("status") == key) for key in RANK}
        status = {
            "generated_at": now_iso(), "epoch": time.time(), "mode": mode, "trigger": args.trigger,
            "partial": bool(args.unit),
            "hermes": {**ident, "changed": changed, "previous": previous_full, "python_from": python_from},
            "overall": worst([r["status"] for r in reports]) if reports else "skip",
            "counts": counts, "units": reports,
        }
        status["failing"] = failing_ids(status)
        if not args.unit:
            # A run of one unit must not hide or clear what the last whole run found.
            write_repair_briefs(status, previous_full)
            if mode == "full" and status["overall"] != "fail":
                state["last_full_pass"] = {"version": ident["version"], "sha": ident["sha"], "at": status["generated_at"]}
            status["alert"] = send_alert(status, state, args.no_alert)
            write_json(STATUS_FILE, status)
            write_json(STATE_FILE, state)
            line = json.dumps({"at": status["generated_at"], "mode": mode, "trigger": args.trigger,
                               "overall": status["overall"], "hermes": describe(ident), "failing": status["failing"]})
            history = HISTORY_FILE.read_text(encoding="utf-8").splitlines() if HISTORY_FILE.is_file() else []
            HISTORY_FILE.write_text("\n".join((history + [line])[-HISTORY_KEEP:]) + "\n", encoding="utf-8")
        if args.json:
            print(json.dumps(status, indent=1))
        else:
            print("\n".join(summary_lines(status)))
        return 1 if status["overall"] == "fail" else 0
    finally:
        try:
            LOCK_FILE.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # the runner must always say why it could not run
        print(f"tuned-health runner failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)
