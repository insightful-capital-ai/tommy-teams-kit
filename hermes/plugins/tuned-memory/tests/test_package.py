"""Two copies of the plugin in one process (the gateway holds every profile's plugins): each copy must run its own
files and its own settings. Loads them the way Hermes does, as packages, in a fresh interpreter."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]

PROBE = r'''
import importlib.util, json, sys, threading, types
sys.path.insert(0, sys.argv.pop(1)); import livesafe; livesafe.install()
sys.modules["hermes_plugins"] = types.ModuleType("hermes_plugins"); sys.modules["hermes_plugins"].__path__ = []
def load(name, d):
    spec = importlib.util.spec_from_file_location(name, d + "/__init__.py", submodule_search_locations=[d])
    m = importlib.util.module_from_spec(spec); m.__package__ = name; m.__path__ = [d]
    sys.modules[name] = m; spec.loader.exec_module(m); return m
class Ctx:
    def register_hook(self, *a, **k): pass
    def register_tool(self, *a, **k): pass
    def register_skill(self, *a, **k): pass
out = []
for name, d in zip(sys.argv[1::2], sys.argv[2::2]):
    m = load(name, d); m.register(Ctx())
    out.append({"core": m.core.__file__, "state": str(m.GUARD.roots.state_dir()), "beats": m.GUARD.beats})
out.append(sorted(k for k in ("core", "guard", "paths", "proof", "audience", "sandbox", "recall", "recall_tool") if k in sys.modules))
out.append({"loops": sorted(t.name for t in threading.enumerate() if t.name.startswith("tuned-memory-")), "refused": livesafe.REFUSED})
print(json.dumps(out))
'''


def test_two_copies_keep_their_own_code_and_settings():
    base = Path(tempfile.mkdtemp(prefix="tm-pkg-", dir="/private/tmp"))
    try:
        dirs = []
        for n in ("a", "b"):
            d = base / n / "tuned-memory"
            shutil.copytree(HERE, d, ignore=shutil.ignore_patterns("tests", "__pycache__", "settings.json"))
            (d / "settings.json").write_text(json.dumps({"heartbeat": False, "roots": {
                "home": str(base / n), "hermes": str(base / n / "hermes"), "watcher": str(base / n / "watcher"),
                "state": str(base / n / "state"), "gateway_pid": str(base / n / "gw.pid")}}))
            dirs.append(str(d))
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        res = subprocess.run([sys.executable, "-I", "-c", PROBE, str(Path(__file__).parent), "hermes_plugins.tm_a", dirs[0], "hermes_plugins.tm_b", dirs[1]],
                             capture_output=True, text=True, timeout=60, env=env, cwd=str(base))
        assert res.returncode == 0, res.stderr[-2000:]
        a, b, bare, threads = json.loads(res.stdout.strip().splitlines()[-1])
        assert threads == {"loops": [], "refused": []}, threads
        assert a["core"].startswith(dirs[0]) and b["core"].startswith(dirs[1]), (a, b)
        assert a["state"] == str(base / "a" / "state") and b["state"] == str(base / "b" / "state")
        assert a["beats"] is False and b["beats"] is False
        assert bare == [], bare     # nothing loaded under a bare name another copy could pick up
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_loops_never_start_when_a_unit_test_imports_the_plugin():
    """No settings.json at all, so the plugin falls back to the live defaults. Loaded the way Hermes loads it, in a
    process that isn't the gateway: register() must start no heartbeat or index loop, and touch nothing live."""
    import livesafe
    base = Path(tempfile.mkdtemp(prefix="tm-pkg-", dir="/private/tmp"))
    try:
        d = base / "tuned-memory"
        shutil.copytree(HERE, d, ignore=shutil.ignore_patterns("tests", "__pycache__", "settings.json"))
        marks = livesafe.live_marks()
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        res = subprocess.run([sys.executable, "-I", "-c", PROBE, str(Path(__file__).parent), "hermes_plugins.tm_live", str(d)],
                             capture_output=True, text=True, timeout=60, env=env, cwd=str(base))
        assert res.returncode == 0, res.stderr[-2000:]
        live, bare, threads = json.loads(res.stdout.strip().splitlines()[-1])
        assert live["state"] == str(Path.home() / ".hermes" / "tuned-memory"), live     # it did take the live defaults
        assert threads == {"loops": [], "refused": []}, threads
        assert livesafe.live_marks() == marks
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_livesafe_refuses_a_live_loop():
    import threading
    import livesafe
    t = threading.Thread(target=lambda: None, name=f"tuned-memory-heartbeat:{livesafe.LIVE_HERMES}/tuned-memory")
    try:
        t.start()
        raise AssertionError("the live loop started")
    except RuntimeError:
        pass
    assert livesafe.REFUSED and livesafe.REFUSED.pop().startswith("tuned-memory-heartbeat:")
    ok = threading.Thread(target=lambda: None, name="tuned-memory-heartbeat:/private/tmp/x/state")
    ok.start(); ok.join()
