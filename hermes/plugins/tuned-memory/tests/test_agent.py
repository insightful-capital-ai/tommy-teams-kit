"""Recall for the owner's other agents (inbox-triage, marketing), over their own data only."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import paths
import recall
import recall_tool

HERE = Path(__file__).resolve().parents[1]


def _world():
    base = Path(os.path.realpath(tempfile.mkdtemp(prefix="tm-agent-", dir="/private/tmp")))
    home = base / "home"; owner = home / ".hermes"; prof = owner / "profiles" / "inbox-triage"
    files = {
        prof / "skills/email/supplier-invoices/SKILL.md": "---\nname: supplier-invoices\n---\nFile supplier invoices from Northwind under Bills.",
        prof / "standing-instructions.md": "[newsletters] [private] Archive the Monday newsletter from Contoso. (1 Dec 2026)\n",
        owner / "skills/claude-projects/proj-cfo/SKILL.md": "---\nname: proj-cfo\n---\nOWNERSKILL Northwind margin is 31 percent.",
        owner / "standing-instructions.md": "[family] [private] OWNERNOTE Northwind birthday dinner. (1 Dec 2026)\n",
        home / "ClaudeLibrary/memory/m.md": "OWNERLIB Northwind board pack is confidential.",
        home / "teams-watcher/state.json": json.dumps({"todo": {"c1": [{"n": 1, "text": "OWNERJOB chase Northwind", "at": 1}]}}),
    }
    for p, text in files.items():
        p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text)
    settings = {"role": "agent", "heartbeat": False,
                "recall": {"library": str(home / "ClaudeLibrary"), "jobs": str(home / "teams-watcher/state.json"),
                           "skills": [str(owner / "skills")]},           # ignored for an agent, on purpose
                "roots": {"home": str(home), "hermes": str(prof), "watcher": str(home / "teams-watcher"),
                          "gateway_pid": str(base / "gw.pid")}}
    sp = base / "settings.json"; sp.write_text(json.dumps(settings))
    return base, home, prof, sp


def test_agent_sources_are_its_own_only():
    base, home, prof, sp = _world()
    roots = paths.Roots.from_settings(json.loads(sp.read_text())["roots"])
    src = recall.Sources.from_settings(roots, json.loads(sp.read_text()))
    assert src.library is None and src.jobs is None
    assert src.skills == [prof / "skills"] and src.notes == [prof / "standing-instructions.md"]
    assert roots.state_dir() == prof / "tuned-memory" and roots.hermes == prof
    texts = " ".join(d["text"] for d in recall.documents(src))
    assert "supplier invoices" in texts and "Contoso" in texts
    for leak in ("OWNERSKILL", "OWNERNOTE", "OWNERLIB", "OWNERJOB"):
        assert leak not in texts, leak


class _G:                       # the parts of core.Guard the recall tool reads
    def __init__(self, sp):
        raw = json.loads(Path(sp).read_text())
        self.settings_path, self.role = sp, "agent"
        self.roots = paths.Roots.from_settings(raw["roots"])
        self.db, self.folder = self.roots.hermes / "state.db", self.roots.watcher / "audience"


def test_agent_recall_builds_on_first_call_and_finds_only_its_own():
    base, home, prof, sp = _world()
    r = recall_tool.Recall(_G(sp)); r.lazy = True
    assert not r.index.exists()
    out = r.run({"query": "Northwind"})
    assert r.index.is_file() and str(r.index).startswith(str(prof))
    assert "supplier-invoices" in out
    for leak in ("OWNERSKILL", "OWNERNOTE", "OWNERLIB", "OWNERJOB", "margin", "birthday", "board pack"):
        assert leak not in out, (leak, out)
    before = r.index.stat().st_mtime
    r.run({"query": "Contoso newsletter"})
    assert r.index.stat().st_mtime == before          # fresh enough: not rebuilt on every call


PROBE = r'''
import importlib.util, json, os, sys, threading, types
sys.path.insert(0, sys.argv.pop(1)); import livesafe; livesafe.install()
open(sys.argv[3], "w").write(json.dumps({"pid": os.getpid()}))       # this process *is* the gateway
sys.modules["hermes_plugins"] = types.ModuleType("hermes_plugins"); sys.modules["hermes_plugins"].__path__ = []
name, d = sys.argv[1], sys.argv[2]
spec = importlib.util.spec_from_file_location(name, d + "/__init__.py", submodule_search_locations=[d])
m = importlib.util.module_from_spec(spec); m.__package__ = name; m.__path__ = [d]; sys.modules[name] = m; spec.loader.exec_module(m)
got = {"hooks": [], "tools": [], "skills": []}
class Ctx:
    def register_hook(self, n, *a, **k): got["hooks"].append(n)
    def register_tool(self, n, *a, **k): got["tools"].append(n)
    def register_skill(self, n, *a, **k): got["skills"].append(n)
m.register(Ctx())
got["role"] = m.GUARD.role
got["loops"] = sorted(t.name for t in threading.enumerate() if t.name.startswith("tuned-memory-"))
got["refused"] = livesafe.REFUSED
print(json.dumps(got))
'''


def _load(settings):
    base = Path(os.path.realpath(tempfile.mkdtemp(prefix="tm-agentpkg-", dir="/private/tmp")))
    d = base / "tuned-memory"
    shutil.copytree(HERE, d, ignore=shutil.ignore_patterns("tests", "__pycache__", "settings.json"))
    settings = {**settings, "roots": {"home": str(base), "hermes": str(base / "hermes"), "watcher": str(base / "watcher"),
                                      "state": str(base / "state"), "gateway_pid": str(base / "gw.pid")}}
    (d / "settings.json").write_text(json.dumps(settings))
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    res = subprocess.run([sys.executable, "-I", "-c", PROBE, str(Path(__file__).parent), "hermes_plugins.tm_agent", str(d),
                          str(base / "gw.pid")], capture_output=True, text=True, timeout=60, env=env, cwd=str(base))
    shutil.rmtree(base, ignore_errors=True)
    assert res.returncode == 0, res.stderr[-2000:]
    return json.loads(res.stdout.strip().splitlines()[-1])


def test_agent_copy_starts_no_loops_even_in_the_gateway():
    got = _load({"role": "agent"})
    assert got["role"] == "agent" and got["loops"] == [] and got["refused"] == []
    assert got["tools"] == ["recall"] and "pre_tool_call" in got["hooks"]


def test_delegate_copy_registers_only_the_send_check():
    got = _load({"role": "delegate"})
    assert got == {"hooks": ["pre_tool_call"], "tools": [], "skills": [], "role": "delegate", "loops": [], "refused": []}


def test_control_owners_copy_in_the_same_probe_does_start_its_loops():
    """Proves the probe really is "the gateway": the owner's role, same set-up, starts both loops (on temp paths)."""
    got = _load({})
    assert got["role"] == "owner" and len(got["loops"]) == 2 and got["refused"] == [], got
