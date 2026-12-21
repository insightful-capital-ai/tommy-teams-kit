"""Tommy's self-test for tuned-health: does the watcher still fit the Hermes it hands messages to?

Run by ~/.hermes/plugins/tuned-health/runner.py (listed in ~/.hermes/tuned-health/units.json),
inside Hermes's own Python. It never reads token.json and never signs in: a second sign-in
could invalidate the one the running watcher holds.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.environ.get("TUNED_HEALTH_LIB") or os.path.expanduser("~/.hermes/plugins/tuned-health"))

from checklib import HERMES_HOME, Report, Skip, Warn, run_hermes  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from identity import BOT, OWNER, SERVICE  # noqa: E402,F401
NEEDED = ("tommy.py", "stop.py", "cost.py", "tools_sync.py", "hermes_env.py", "transcribe.py", "config.json", "access.json", "token.json")
CHAT_FLAGS = ("--oneshot", "--format", "stream-json", "--continue", "--create-if-missing", "--query-file",
              "--image", "--provider", "--model", "--reasoning", "--toolsets")
PROBE = "tuned-health-probe"
PONG = "This is an automatic health check. Reply with exactly one word: pong"

report = Report("tommy", f"{BOT} in Teams (the watcher)", connector="teams-tommy", kind="program",
                files=[HERE / "tommy.py", HERE / "tools_sync.py", HERE / "stop.py", HERE / "cost.py",
                       HERE / "logs" / "tommy.log"])


def tommy():
    """tommy.py loaded as a module (it is standard library only and does nothing on import)."""
    if "tommy" not in sys.modules:
        spec = importlib.util.spec_from_file_location("tommy", HERE / "tommy.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules["tommy"] = module
        spec.loader.exec_module(module)
    return sys.modules["tommy"]


def config():
    T = tommy()
    return T.load("config.json", T.DEFAULT_CONFIG)


def watchers():
    """(pid, started epoch, command) for each running `tommy.py run`."""
    done = subprocess.run(["ps", "-axo", "pid=,lstart=,command="], capture_output=True, text=True, timeout=20,
                          env=dict(os.environ, LC_ALL="C"))
    found = []
    for line in done.stdout.splitlines():
        parts = line.split(None, 6)
        if len(parts) < 7 or "tommy.py run" not in parts[6] or "ython" not in parts[6].split()[0]:
            continue
        try:
            started = time.mktime(time.strptime(" ".join(parts[1:6]), "%a %b %d %H:%M:%S %Y"))
        except ValueError:
            started = 0
        found.append((int(parts[0]), started, parts[6]))
    return found


@report.check("files", f"{BOT}'s files are in place",
              fix=f"Restore the missing file from the Hermes backup repo. token.json is {BOT}'s sign-in: if it "
                  "is the one missing, the owner signs in again with `python3 -I tommy.py login`.")
def _files():
    missing = [name for name in NEEDED if not (HERE / name).exists()]
    assert not missing, "missing: " + ", ".join(missing)
    return f"{len(NEEDED)} files"


@report.check("selftest", f"{BOT}'s own access and command tests pass",
              fix="Run `python3 -I tommy.py selftest` in ~/tommy-teams and fix the lines marked FAIL.")
def _selftest():
    python = shutil.which("python3") or "/usr/bin/python3"   # the interpreter the watcher is started with
    done = subprocess.run([python, "-I", str(HERE / "tommy.py"), "selftest"], capture_output=True, text=True,
                          timeout=120, cwd=str(HERE))
    lines = done.stdout.strip().splitlines()
    failed = [ln[5:] for ln in lines if ln.startswith("FAIL")]
    assert done.returncode == 0 and not failed, (
        f"{len(failed)} failed: " + "; ".join(failed[:6]) if failed else f"exit {done.returncode}: {done.stderr.strip()[-300:]}")
    return lines[-1] if lines else "passed"


@report.check("hermes-flags", f"Hermes still accepts the options {BOT} calls it with",
              fix=f"{BOT} builds his `hermes chat` call in ask_hermes() and model_flags() in tommy.py. Compare "
                  "the option named here with `hermes chat --help` and update the call.")
def _flags():
    code, out, err = run_hermes(["chat", "--help"], 60)
    assert code == 0, f"`hermes chat --help` exited {code}: {err[-200:]}"
    missing = [flag for flag in CHAT_FLAGS if flag not in out]
    code, top, _ = run_hermes(["--help"], 60)
    if "--profile" not in top:
        missing.append("--profile")
    assert not missing, "no longer offered: " + ", ".join(missing)
    return f"{len(CHAT_FLAGS) + 1} options"


@report.check("profiles", f"The Hermes profiles {BOT} runs other people in exist",
              fix="Run `./setup.sh profiles` from the kit: it creates any missing profile, rebuilds the two with tools "
                  "(tools_sync.py) and restarts the gateway.")
def _profiles():
    cfg = config()
    names = [cfg[key] for key in ("guest_profile", "ro_profile", "rw_profile")]
    missing = [name for name in names if not (HERMES_HOME / "profiles" / name / "config.yaml").is_file()]
    assert not missing, "missing profile: " + ", ".join(missing)
    return ", ".join(names)


@report.check("default-model", f"{BOT} reads the same default model Hermes uses",
              fix="default_model() in tommy.py reads the model block of ~/.hermes/config.yaml with a pattern. "
                  "If Hermes changed that block's layout, update the pattern.")
def _default_model():
    from hermes_cli.config import load_config
    block = (load_config() or {}).get("model") or {}
    hermes = (str(block.get("default") or block.get("model") or ""), str(block.get("provider") or ""))
    mine = tommy().default_model()
    assert mine == hermes, f"{BOT} reads {mine}, Hermes uses {hermes}"
    return f"{hermes[0]} ({hermes[1]})"


@report.check("model-list", f"{BOT} offers the same models as the Hermes bot",
              fix=f"{BOT} reads ~/.hermes/tuned-teams/catalog.json, else the default list in the tuned-teams "
                  "plugin folder. Fix whichever is named here; the list needs key, label, provider and model.")
def _model_list():
    T = tommy()
    rows = T.model_list()
    if rows is T.MODELS_BUILTIN:
        raise Warn(f"the shared model list could not be read, so {BOT} is using his built-in pair")
    sys.path.insert(0, str(HERMES_HOME / "plugins" / "tuned-teams"))
    import core
    shared = [(m["key"], m["provider"], m["model"]) for m in core.load_catalog()["models"]]
    mine = [(m["key"], m["provider"], m["model"]) for m in rows]
    assert mine == shared, f"{BOT} offers {mine}, the bot offers {shared}"
    return ", ".join(m["key"] for m in rows)


@report.check("voice", f"Voice messages sent to {BOT} in Teams can be transcribed",
              fix="Run `python3 -I transcribe.py --selftest` in the watcher's folder and follow what it says. Usually "
                  "Hermes' speech-to-text is off: run `hermes tools`, choose Speech-to-Text, then Local Whisper.")
def _voice():
    import json
    done = subprocess.run([sys.executable, "-I", str(HERE / "transcribe.py"), "--selftest"], capture_output=True,
                          text=True, timeout=300, cwd=str(Path.home()))
    line = next((ln for ln in done.stdout.splitlines() if ln.startswith("TOMMY_STT ")), "")
    res = json.loads(line[len("TOMMY_STT "):]) if line else {}
    if res.get("success") is None and line:
        raise Skip(res.get("error") or "no test clip could be made here")
    if not res.get("success"):
        raise Warn((res.get("error") or done.stderr.strip()[-300:] or f"exit {done.returncode}")[:400])
    return f"heard the test clip ({res.get('provider') or 'speech-to-text'})"


@report.check("watcher", "The watcher is running, on the current code",
              fix=f"The watcher is the launchd service {SERVICE} (plist in "
                  "~/Library/LaunchAgents). Restart it, which also loads the current tommy.py, with "
                  f"`launchctl kickstart -k gui/$(id -u)/{SERVICE}`. If it will not stay "
                  "up, read ~/tommy-teams/logs/service-errors.log.")
def _watcher():
    running = watchers()
    assert running, f"no `tommy.py run` process: {BOT} is not answering anyone"
    if len(running) > 1:
        raise Warn(f"{len(running)} watchers are running (pids {', '.join(str(p) for p, _, _ in running)}); replies may double up")
    pid, started, command = running[0]
    if "--dry-run" in command:
        raise Warn(f"the watcher (pid {pid}) is in dry-run: replies are logged, not sent")
    changed = (HERE / "tommy.py").stat().st_mtime
    if started and changed > started:
        raise Warn(f"the watcher (pid {pid}) started {time.strftime('%H:%M', time.localtime(started))} but tommy.py "
                   f"changed {time.strftime('%H:%M', time.localtime(changed))}: restart it to load the current code")
    return f"pid {pid}, since {time.strftime('%a %H:%M', time.localtime(started))}"


@report.check("log", "The watcher signed in and is polling without errors",
              fix="Read the end of ~/tommy-teams/logs/tommy.log. A sign-in error means the owner signs in "
                  "again with `python3 -I tommy.py login`.")
def _log():
    path = HERE / "logs" / "tommy.log"
    if not path.is_file():
        raise Skip("no log yet")
    with open(path, "rb") as handle:
        handle.seek(max(path.stat().st_size - 200_000, 0))
        lines = handle.read().decode("utf-8", "replace").splitlines()
    starts = [i for i, line in enumerate(lines) if " Watching as " in line]
    assert starts, "the log has no 'Watching as' line: the watcher never got as far as signing in"
    # Only count and time the errors; the lines can quote chat content, which stays in the log.
    errors = [line[:19] for line in lines[starts[-1]:] if " ERROR " in line]
    if errors:
        raise Warn(f"{len(errors)} error line(s) since the watcher last started, the latest at {errors[-1]}")
    return "signed in as " + lines[starts[-1]].split(" Watching as ", 1)[1].split(";", 1)[0]


@report.check("handoff", f"{BOT}'s hand-off to Hermes returns an answer", full=True, live=True,
              fix="Run the command ask_hermes() builds, by hand, and read the error: "
                  "`echo hi | hermes -p tommyguest chat --oneshot --format stream-json --continue test "
                  "--create-if-missing --query-file -`.")
def _handoff():
    T = tommy()
    reply = T.ask_hermes(config(), "guest", PROBE, PONG)
    assert "pong" in reply.lower(), f"unexpected reply: {reply[:200]}"
    return "answered on the default model"


@report.check("model-switch", "A chat switched with /model really runs on that model and effort", full=True, live=True,
              fix=f"{BOT} files each model and effort under its own conversation name (session_name) and passes "
                  "--provider, -m and --reasoning when it starts. If Hermes now applies them differently, "
                  "check `hermes chat --help` and how a continued conversation treats those options.")
def _model_switch():
    T, cfg = tommy(), config()
    default = T.default_model()
    row = next((m for m in T.model_list() if (m["model"], m["provider"]) != default), None)
    if row is None:
        raise Skip("there is no second model on the list to switch to")
    choice = (row, "low")
    session = T.session_name("guest", PROBE, (), T.model_flags("guest", choice)[1])
    for _ in range(2):          # the first call starts the conversation, the second continues it
        reply = T.ask_hermes(cfg, "guest", PROBE, PONG, choice=choice)
        assert "pong" in reply.lower(), f"unexpected reply from {row['label']}: {reply[:200]}"
    real = T.hermes_model(cfg, session, cfg["guest_profile"])
    effort = T.hermes_effort(cfg, session, cfg["guest_profile"])
    assert real == (row["model"], row["provider"]), f"asked for {row['model']} ({row['provider']}), Hermes says {real}"
    assert effort == "low", f"asked for thinking effort low, Hermes says {effort}"
    return f"{real[0]} ({real[1]}), effort {effort}"


report.finish()
