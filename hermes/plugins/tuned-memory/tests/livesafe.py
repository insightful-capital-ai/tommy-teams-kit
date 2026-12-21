"""Test-only tripwire: no test may start the plugin's background loops against the owner's live folders.

install() wraps threading.Thread.start. A tuned-memory thread (heartbeat or index rebuild) whose name points at the
live Hermes folder is refused before it starts and recorded; the run then fails. Every test runner and any helper
that loads the plugin in a separate interpreter calls install() first. An early build started both loops in a live
gateway by accident; this keeps a test from doing the same in any process it controls.
"""

from __future__ import annotations

import threading
from pathlib import Path

LIVE_HERMES = str(Path.home() / ".hermes")
REFUSED: list = []
_real_start = threading.Thread.start


def is_live_loop(name: str) -> bool:
    name = name or ""
    return name.startswith("tuned-memory-") and (LIVE_HERMES + "/") in (name + "/")


def install() -> None:
    def start(self, *a, **k):
        if is_live_loop(self.name):
            REFUSED.append(self.name)
            raise RuntimeError(f"livesafe: a test tried to start {self.name} against the live Hermes folder")
        return _real_start(self, *a, **k)
    threading.Thread.start = start


def live_marks() -> dict:
    """Modified times of the live files a test must never change (the index the live gateway may hold)."""
    out = {}
    for p in (Path(LIVE_HERMES) / "tuned-memory" / "index.db",):
        try:
            out[str(p)] = p.stat().st_mtime
        except OSError:
            out[str(p)] = None
    return out
