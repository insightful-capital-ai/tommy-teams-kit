"""The hook glue: audience lookup, decision, proof, heartbeat. Kept apart from __init__ so tests import it."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Optional

import hashlib

try:                        # inside Hermes: this plugin's own package (see __init__.py)
    from . import audience, guard, names, paths, proof
except ImportError:         # the tests and health.py load the files directly
    import audience, guard, names, paths, proof  # noqa: E401

log = logging.getLogger("tuned-memory")
HERE = Path(__file__).resolve().parent
VERSION = "0.1.0"
CANARY_SESSION = "tuned-memory-canary"
CANARY_TITLE = "f-canary"        # after the watcher's session prefix (names.N.session_prefix)
HEARTBEAT_EVERY = 60
GATEWAY_WAIT = 180      # seconds a starting gateway has to write gateway.pid
GATEWAY_POLL = 2


class Guard:
    def __init__(self, settings_path: Optional[Path] = None):
        self.settings_path = settings_path or HERE / "settings.json"
        try:
            raw = json.loads(Path(self.settings_path).read_text())
        except (OSError, ValueError):
            raw = {}
        self.roots = paths.Roots.from_settings(raw.get("roots", {}))
        self.settings = guard.Settings.load(self.settings_path)
        r = raw.get("roots", {})
        self.db = Path(os.path.expanduser(r["db"])) if r.get("db") else self.roots.hermes / "state.db"
        self.names = names.configure(raw, self.roots.watcher)
        self.folder = self.roots.watcher / "audience"
        self.skills = Path(os.path.expanduser(r["skills"])) if r.get("skills") else self.roots.hermes / "skills"
        self.pid_file = Path(os.path.expanduser(r["gateway_pid"])) if r.get("gateway_pid") else self.roots.hermes / "gateway.pid"
        self.beats = raw.get("heartbeat", True) is not False
        self.gate = (raw.get("writes", {}) or {}).get("injection_gate", "on") != "off"
        # "owner" (default): the owner's own Hermes. "delegate": the watcher's read-only / read-write profiles, outside-send
        # check only. "agent": another of the owner's agents (recall over its own skills, notes and chats; no loops).
        self.role = str(raw.get("role", "owner")).lower()
        self.delegate = raw.get("delegate", {}) or {}
        self.tainted = {}           # (title, turn) -> time: this turn read content from outside the owner's own words

    # ---------------------------------------------------------------- pre_tool_call
    def pre(self, **kw):
        tool = str(kw.get("tool_name") or "")
        args = kw.get("args") if isinstance(kw.get("args"), dict) else {}
        sid, conv = str(kw.get("session_id") or ""), str(kw.get("conversation_id") or "")
        call = str(kw.get("tool_call_id") or "")
        canary = sid == CANARY_SESSION
        if self.role == "delegate" and not canary:
            try:
                return guard.delegate_check(tool, args, self.delegate)
            except Exception:
                log.exception("tuned-memory: delegate check failed")
                # Closed only for what could be a send; everything else in a delegate profile is unchanged.
                if re.search(r"send|forward|reply|event|tool_call", tool, re.I):
                    return guard.block("BLOCKED: the safety check failed. Reply with exactly " + guard.NEEDS_MARK +
                                       " followed by what you would do, in under 15 words.")
                return None
        try:
            if canary:
                aud = audience.Audience(self.names.session_prefix + CANARY_TITLE, dict(audience.STRICTEST), "canary")
            else:
                aud = audience.find(self.db, self.folder, sid, conv)
            if aud is None:
                return None
            mine = proof.own(self.folder, aud.title) if not canary else {"calls": set(), "procs": set()}
            ctx = guard.Context(self.roots, self.settings, frozenset(mine["calls"]), frozenset(mine["procs"]), self.skills)
            turn = (aud.title, str(aud.record.get("prompt_sha") or aud.record.get("t") or ""))
            if guard.reads_outside(tool) and not canary:
                self.tainted[turn] = time.time()
                if len(self.tainted) > 500:
                    for k in sorted(self.tainted, key=self.tainted.get)[:250]:
                        self.tainted.pop(k, None)
            try:
                out = guard.decide(tool, args, aud, ctx)
                if (out is None or out.get("action") == "modify") and tool in guard.GATED and self.gate and not canary:
                    out = self.injection_gate(tool, (out or {}).get("args") or args, aud, turn) or out
            except Exception as e:      # an error inside a Teams conversation closes the call
                log.exception("tuned-memory: decision failed")
                out = guard.block(guard.say("BLOCKED: the safety check failed ({kind}). Reply only: "
                                            "\"I can't do that right now. I've let {owner} know.\"",
                                            kind=type(e).__name__))
            if not canary:
                entry = {"kind": "call", "id": call, "tool": tool, "d": (out or {}).get("action", "allow"),
                         "shared": aud.shared, "owner": aud.from_owner, "why": aud.reason}
                if out and out.get("message") == guard.not_owner_write():
                    entry["kind"] = "save_refused"
                proof.add(self.folder, aud.title, entry)
            return out
        except Exception:
            log.exception("tuned-memory: guard failed")
            # Unknown whether this is a Teams call: closed while Teams is busy, open otherwise.
            if canary or audience.teams_busy(self.folder):
                return guard.block(guard.say("BLOCKED: the safety check failed. Reply only: \"I can't do that right "
                                             "now. I've let {owner} know.\""))
            return None

    # ---------------------------------------------------------------- injection gate
    def injection_gate(self, tool, args, aud, turn):
        """Hold a save of an address, a link or a send, forward or cc instruction in a turn with outside content. On a
        later turn in the same chat where the owner's whole message is a yes, a save of the same kind whose addresses were
        all in a held one goes through, and that hold is cleared."""
        what, items = guard.gate_items(tool, args)
        if not what:
            return None
        outside = bool(aud.record.get("outside") or turn in self.tainted)
        path = self.roots.state_dir() / "held.json"
        if not outside and not path.exists():
            return None
        try:
            held = json.loads(path.read_text())
        except (OSError, ValueError):
            held = {}
        now = time.time()
        held = {k: v for k, v in held.items() if now - float(v.get("t", 0)) < 86400}
        if aud.record.get("yes") and aud.from_owner:
            for k, v in list(held.items()):
                if v.get("title") == aud.title and v.get("tool") == tool and set(items) <= set(v.get("items", ())):
                    held.pop(k)
                    self._save_held(path, held)
                    return None         # the owner said yes to this: saved, and the hold is cleared
        if not outside:
            return None
        key = hashlib.sha256(json.dumps([aud.title, tool, list(items), what]).encode()).hexdigest()[:16]
        held[key] = {"t": now, "title": aud.title, "tool": tool, "what": what, "items": list(items)}
        self._save_held(path, held)
        return guard.block(guard.say(guard.HELD, what=what))

    @staticmethod
    def _save_held(path, held):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(held))
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)

    # ---------------------------------------------------------------- post_tool_call
    def post(self, **kw):
        """Re-index a note or skill the assistant just wrote; remember background processes a Teams conversation starts."""
        try:
            tool = str(kw.get("tool_name") or kw.get("function_name") or "")
            rec = getattr(self, "recall", None)
            if rec is not None and tool in ("write_file", "patch", "skill_manage"):
                args = kw.get("args") if isinstance(kw.get("args"), dict) else (kw.get("function_args") or {})
                rec.touched(tool, args)
            if tool != "terminal":
                return None
            sid, conv = str(kw.get("session_id") or ""), str(kw.get("conversation_id") or "")
            if sid == CANARY_SESSION:
                return None
            res = kw.get("result")
            text = res if isinstance(res, str) else json.dumps(res, default=str)
            m = re.search(r'"session_id"\s*:\s*"([^"]+)"', text or "")
            if not m:
                return None
            aud = audience.find(self.db, self.folder, sid, conv)
            if aud is not None and aud.shared:
                proof.add(self.folder, aud.title, {"kind": "proc", "proc": m.group(1)})
        except Exception:
            log.exception("tuned-memory: post hook failed")
        return None

    # ---------------------------------------------------------------- heartbeat
    def canary(self) -> dict:
        """Run fake calls for a shared Teams chat through Hermes' real hook path."""
        checks = {}
        try:
            from hermes_cli.plugins import _dispatch_pre_tool_call_hooks as dispatch
        except Exception as e:
            return {"ok": False, "checks": {"dispatch": f"Hermes' hook path is gone: {e}"}}
        ids = dict(session_id=CANARY_SESSION, conversation_id=CANARY_SESSION, tool_call_id="canary", task_id="",
                   turn_id="", api_request_id="")
        try:
            msg, _ = dispatch("read_file", {"path": str(self.roots.hermes / ".env")}, **ids)
            checks["protected_read_blocked"] = bool(msg)
            msg, mod = dispatch("terminal", {"command": "true"}, **ids)
            checks["terminal_sandboxed"] = bool(mod) and "sandbox-exec" in str(mod.get("command", ""))
            msg, _ = dispatch("browser_exec", {"code": "print(1)"}, **ids)
            checks["browser_off"] = bool(msg)
            msg, _ = dispatch("some_future_tool", {}, **ids)
            checks["unknown_tool_off"] = bool(msg)
        except Exception as e:
            checks["dispatch"] = f"error: {e}"
        ok = all(v is True for v in checks.values()) and len(checks) == 4
        return {"ok": ok, "checks": checks}

    def heartbeat(self) -> dict:
        result = self.canary()
        try:
            import hermes_cli
            hv = str(getattr(hermes_cli, "__version__", ""))
        except Exception:
            hv = ""
        beat = {"ok": result["ok"], "t": round(time.time(), 3), "pid": os.getpid(), "checks": result["checks"],
                "hermes": hv, "plugin": VERSION}
        p = self.roots.state_dir() / "heartbeat.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(beat))
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
        return beat

    def gateway_pid(self) -> Optional[int]:
        try:
            return int(json.loads(self.pid_file.read_text())["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def is_gateway(self) -> Optional[bool]:
        """True: this process is the gateway. False: another running process is (this is a hermes command or the
        dashboard). None: not known yet. A gateway that is starting loads its plugins before it writes its own
        gateway.pid, so for a moment the file is missing or still names the gateway that has just exited."""
        pid = self.gateway_pid()
        if pid == os.getpid():
            return True
        if pid is None:
            return None
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return None
        except OSError:
            return False
        return False

    def when_gateway(self, start, what: str):
        """Run start() once this process is known to be the gateway: now, or from a short-lived thread that waits
        up to GATEWAY_WAIT seconds for the starting gateway to write gateway.pid. Without the wait, a gateway
        restart or a reboot left the heartbeat and the index loop switched off, and every shared-chat turn closed."""
        state = self.is_gateway()
        if state:
            return start()
        if state is False:
            return None
        name = f"tuned-memory-wait:{what}:{self.roots.state_dir()}"
        if any(t.name == name and t.is_alive() for t in threading.enumerate()):
            return None

        def wait():
            end = time.time() + GATEWAY_WAIT
            while time.time() < end and HERE.is_dir():
                time.sleep(GATEWAY_POLL)
                state = self.is_gateway()
                if state:
                    start()
                    return
                if state is False:
                    return
        t = threading.Thread(target=wait, name=name, daemon=True)
        t.start()
        return t

    def start_heartbeat(self, home: Optional[Path] = None):
        """Only the gateway process beats. Any other process that loads the plugin (a hermes command, the
        dashboard) leaves the heartbeat alone, so the watcher never reads one from the wrong process."""
        if not self.beats:
            return None
        return self.when_gateway(lambda: self._start_heartbeat(home), "heartbeat")

    def _start_heartbeat(self, home: Optional[Path] = None):
        if self.gateway_pid() != os.getpid():
            return None
        name = f"tuned-memory-heartbeat:{self.roots.state_dir()}"
        if any(t.name == name and t.is_alive() for t in threading.enumerate()):
            return None         # a plugin reload: the beat already running sends canaries through the new hooks

        def loop():
            token = None
            try:
                from hermes_constants import set_hermes_home_override
                token = set_hermes_home_override(str(home or HERE.parents[1]))   # this profile's hooks
            except Exception:
                pass
            time.sleep(2)
            while self.gateway_pid() == os.getpid() and HERE.is_dir():
                try:
                    self.heartbeat()
                except Exception:
                    log.exception("tuned-memory: heartbeat failed")
                time.sleep(HEARTBEAT_EVERY)
        t = threading.Thread(target=loop, name=name, daemon=True)
        t.start()
        return t
