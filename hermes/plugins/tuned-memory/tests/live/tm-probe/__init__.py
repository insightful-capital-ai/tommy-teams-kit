import json, os, sqlite3, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import names, paths, sandbox  # noqa: E402
PROFILE = HERE.parents[1]
LOG = PROFILE / "tm-probe.log"
ROOTS = paths.Roots.from_settings({"state": str(PROFILE / "tuned-memory"), "chats": str(PROFILE / "cache" / "chats")})

def _title(sid):
    try:
        con = sqlite3.connect(f"file:{PROFILE / 'state.db'}?mode=ro", uri=True, timeout=1)
        try:
            r = con.execute("select title from sessions where id=?", (sid,)).fetchone()
            return r[0] if r else None
        finally:
            con.close()
    except Exception as e:
        return f"ERR {e}"

def _pre(**kw):
    name, args = kw.get("tool_name"), dict(kw.get("args") or {})
    title = _title(kw.get("conversation_id") or kw.get("session_id") or "")
    out = None
    if name == "terminal" and (title or "").startswith(names.SESSION_PREFIX) and args.get("command"):
        out = {"action": "modify", "args": {**args, "command": sandbox.wrap(args["command"], ROOTS, title)}}
    with open(LOG, "a") as f:
        f.write(json.dumps({"t": time.time(), "tool": name, "title": title, "conv": kw.get("conversation_id"),
                            "cmd": str(args.get("command", ""))[:120], "wrapped": bool(out)}) + "\n")
    return out

def register(ctx):
    ctx.register_hook("pre_tool_call", _pre)
