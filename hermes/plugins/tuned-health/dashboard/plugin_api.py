"""Health page API. Mounted at /api/plugins/tuned-health/, behind the dashboard's sign-in.

Routes:
  GET  /status   the latest result, whether a check is running, and the recent runs
  POST /run      start a check: {"mode": "quick" | "full"}. Needs the header `X-Tuned-Health: 1`

It reads the files the runner writes and starts the runner. It runs nothing it is given: the
only input is the word "quick" or "full". A page on another site cannot send the custom header
without the dashboard's permission, which it never gets.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

try:
    from fastapi import APIRouter, HTTPException, Request
except ModuleNotFoundError:  # imported outside the dashboard (a test): no routes are served
    Request = object

    class HTTPException(Exception):
        def __init__(self, status_code: int, detail: str = ""):
            super().__init__(detail)
            self.status_code, self.detail = status_code, detail

    class APIRouter:
        def get(self, *_a, **_k):
            return lambda fn: fn

        post = get

PLUGIN_DIR = Path(__file__).resolve().parent.parent
HERMES_HOME = PLUGIN_DIR.parent.parent
DATA = HERMES_HOME / "plugin-data" / "tuned-health"
SETTINGS = HERMES_HOME / "tuned-health" / "settings.json"
LOCK_MAX_AGE = 900

router = APIRouter()


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _running() -> bool:
    lock = _read(DATA / "run.lock", {})
    try:
        os.kill(int(lock.get("pid")), 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return False
    return time.time() - float(lock.get("at") or 0) < LOCK_MAX_AGE


def _history(count: int = 8) -> list:
    try:
        lines = (DATA / "history.jsonl").read_text(encoding="utf-8").splitlines()[-count:]
    except OSError:
        return []
    rows = []
    for line in reversed(lines):
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


@router.get("/status")
def status() -> dict[str, Any]:
    settings = _read(SETTINGS, {})
    return {
        "status": _read(DATA / "status.json", None),
        "running": _running(),
        "history": _history(),
        "now": time.time(),
        "alert_targets": settings.get("alert_targets", ["teams"]) if isinstance(settings, dict) else ["teams"],
        "repairs_dir": "~/.hermes/plugin-data/tuned-health/repairs",
    }


@router.post("/run")
def run(body: dict, request: Request) -> dict[str, Any]:
    if request.headers.get("x-tuned-health") != "1":
        raise HTTPException(status_code=403, detail="This request did not come from the Health page.")
    mode = "full" if isinstance(body, dict) and body.get("mode") == "full" else "quick"
    if _running():
        return {"started": False, "running": True}
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / "runner.log", "ab") as log:
        # No alert for a run someone started from this page: they are looking at the result.
        subprocess.Popen([sys.executable, "-I", str(PLUGIN_DIR / "runner.py"), "--mode", mode, "--no-alert",
                          "--trigger", "dashboard"],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, cwd=str(DATA))
    return {"started": True, "mode": mode}
