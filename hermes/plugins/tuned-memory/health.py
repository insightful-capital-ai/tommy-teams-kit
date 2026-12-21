"""Self-test for tuned-memory. Run by tuned-health; prints one JSON report.

Run it by hand with:  hermes tuned-health run --unit tuned-memory
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, os.environ.get("TUNED_HEALTH_LIB") or str(HERE.parent / "tuned-health"))
sys.path.insert(0, str(HERE))

from checklib import Report, Warn, gateway_pid  # noqa: E402
import names  # noqa: E402
import paths  # noqa: E402
import sandbox  # noqa: E402

FILES = ["__init__.py", "core.py", "guard.py", "audience.py", "proof.py", "paths.py", "sandbox.py", "urls.py",
         "names.py", "recall.py", "recall_tool.py", "memory_index.py", "plugin.yaml", "health.py",
         "skills/skill-builder/SKILL.md"]
MAX_AGE = 180

report = Report("tuned-memory", "Keeps the Teams assistant's chats with other people apart, and fast recall",
                files=[HERE / name for name in FILES])
try:
    _settings = json.loads((HERE / "settings.json").read_text())
except (OSError, ValueError):
    _settings = {}
ROOTS = paths.Roots.from_settings(_settings.get("roots", {}))
N = names.configure(_settings, ROOTS.watcher)


@report.check("files", "The plugin's files are in place", fix="Restore the missing file from the setup kit.")
def _files():
    missing = [name for name in FILES if not (HERE / name).is_file()]
    assert not missing, f"missing: {', '.join(missing)}"
    return f"{len(FILES)} files"


@report.check("sandbox", "macOS can run the terminal sandbox",
              fix="sandbox-exec is missing or refused a test profile. Until it works, chats with others get no terminal.")
def _sandbox():
    assert sandbox.available(), "/usr/bin/sandbox-exec did not run a test command"
    return "sandbox-exec works"


@report.check("heartbeat", "The guard is checking every tool call in shared chats",
              fix=N.say("Run `hermes plugins enable tuned-memory`. If it is enabled, read the gateway log for "
                        "'tuned-memory'. Until this passes, {assistant} hands shared-chat work to {owners} private "
                        "chat."),
              live=True)
def _heartbeat():
    path = ROOTS.state_dir() / "heartbeat.json"
    assert path.is_file(), "no heartbeat: the plugin is not running in the gateway"
    beat = json.loads(path.read_text())
    age = time.time() - float(beat.get("t", 0))
    pid = gateway_pid()
    assert beat.get("ok"), f"the last canary failed: {beat.get('checks')}"
    assert age < MAX_AGE, f"the last heartbeat is {int(age)} s old"
    assert pid is None or beat.get("pid") == pid, f"the heartbeat came from process {beat.get('pid')}, the gateway is {pid}"
    return f"passed {int(age)} s ago in the gateway (Hermes {beat.get('hermes') or '?'}, plugin {beat.get('plugin')})"


@report.check("recall_index", "Recall's index is fresh",
              fix="The gateway rebuilds it every 10 minutes. Read the gateway log for 'tuned-memory: index'.", live=True)
def _recall_index():
    path = ROOTS.state_dir() / "index.db"
    assert path.is_file(), "no index yet: recall is searching chat history only"
    age = time.time() - path.stat().st_mtime
    assert age < 1800, f"the index is {int(age / 60)} minutes old"
    assert oct(path.stat().st_mode & 0o777) == "0o600", "the index file is readable by other users"
    return f"rebuilt {int(age / 60)} min ago, {path.stat().st_size // 1_000_000} MB"


@report.check("alerts", N.say("No guard alert is waiting to reach {admin}"),
              fix=N.say("Open alerts.jsonl in the watcher's folder ({path}). An alert stays there when the alert chat "
                        "failed its member check.", path=ROOTS.watcher / "alerts.jsonl"))
def _alerts():
    path = ROOTS.watcher / "alerts.jsonl"
    if not path.is_file():
        return "none"
    waiting = []
    for line in path.read_text().splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not entry.get("sent"):
            waiting.append(entry)
    if waiting:
        last = waiting[-1]
        raise Warn(f"{len(waiting)} alert(s) not delivered; latest: {last.get('what', '')[:200]}")
    return "all delivered"


report.finish()
