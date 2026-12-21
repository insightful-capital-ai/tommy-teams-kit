"""Run the tuned-memory tests:  python3 -I tests/run.py [name-filter]

Each tests/test_*.py defines functions named test_*. A test passes when it returns without
raising. Prints one line per failure and a final "N of M passed".
"""

from __future__ import annotations

import importlib.util
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import livesafe  # noqa: E402
from names import WATCHER_FOLDER  # noqa: E402

livesafe.install()

WATCHER = Path.home() / WATCHER_FOLDER
LIVE = [Path.home() / ".hermes" / "tuned-memory", Path.home() / ".hermes" / "cache" / "chats",
        WATCHER / "audience", WATCHER / "alerts.jsonl"]


def live_snapshot():
    """Names under the live places a test must never write: the owner's Hermes and the watcher's folder."""
    out = set()
    for p in LIVE:
        if p.exists():
            out.add(str(p))
            out.update(str(c) for c in p.rglob("*")) if p.is_dir() else None
    tt = WATCHER
    out.update(str(c) for c in tt.iterdir()) if tt.is_dir() else None
    return out


def main() -> int:
    flt = sys.argv[1] if len(sys.argv) > 1 else ""
    passed = total = 0
    before = live_snapshot()
    marks = livesafe.live_marks()
    for f in sorted(HERE.glob("test_*.py")):
        spec = importlib.util.spec_from_file_location(f.stem, f)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for name in sorted(n for n in dir(mod) if n.startswith("test_")):
            if flt and flt not in f"{f.stem}.{name}":
                continue
            total += 1
            try:
                getattr(mod, name)()
                passed += 1
            except Exception:
                print(f"FAIL {f.stem}.{name}")
                print("  " + traceback.format_exc().strip().replace("\n", "\n  "))
    if livesafe.REFUSED:
        total += 1
        print("FAIL a test tried to start a background loop against the live folders: " + ", ".join(livesafe.REFUSED[:5]))
    if livesafe.live_marks() != marks:
        total += 1
        print("FAIL a live file changed during the tests: " + str(livesafe.live_marks()))
    new = sorted(live_snapshot() - before)
    if new:
        total += 1
        print("FAIL the tests wrote into live folders: " + ", ".join(new[:10]))
    print(f"{passed} of {total} passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
