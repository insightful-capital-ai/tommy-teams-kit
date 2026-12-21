"""The guard's per-conversation proof: one line for every tool call it handled in a Teams conversation.

<watcher folder>/audience/<title>.proof, written by the guard inside the gateway; a sandboxed command cannot write it.
After each turn the watcher compares Hermes' own list of tool calls with this file. A call missing from it means
the guard did not see that call (the hook broke mid-turn), and the reply is not posted to a shared chat.

Kinds of line: "call" (a tool call and what the guard did), "proc" (a background process this conversation
started), "save_refused" (someone other than the owner asked the assistant to remember something; the watcher tells the
owner).
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

KEEP = 1000
_LOCK = threading.Lock()


def path_for(folder: Path, title: str) -> Path:
    return Path(folder) / (re.sub(r"[^A-Za-z0-9._-]", "_", title) + ".proof")


def add(folder: Path, title: str, entry: dict) -> None:
    p = path_for(folder, title)
    line = json.dumps({"t": round(time.time(), 3), **entry}, separators=(",", ":"))
    with _LOCK:
        p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(line + "\n")
        try:
            if p.stat().st_size > 400_000:
                lines = p.read_text().splitlines()[-KEEP:]
                tmp = p.with_suffix(".proof.tmp")
                tmp.write_text("\n".join(lines) + "\n")
                os.chmod(tmp, 0o600)
                os.replace(tmp, p)
        except OSError:
            pass


def entries(folder: Path, title: str) -> list[dict]:
    try:
        out = []
        for line in path_for(folder, title).read_text().splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out
    except OSError:
        return []


def own(folder: Path, title: str) -> dict:
    """{"calls": tool call ids, "procs": background process ids} recorded for this conversation."""
    calls, procs = set(), set()
    for e in entries(folder, title):
        if e.get("kind") == "proc" and e.get("proc"):
            procs.add(str(e["proc"]))
        elif e.get("id"):
            calls.add(str(e["id"]))
    return {"calls": calls, "procs": procs}
