"""The recall tool: one search over the owner's library, skills, notes, open jobs and chat history.

Who may see what is decided by the conversation the call comes from (audience.find):
- outside Teams (dashboard, phone, terminal, cron) and the owner in their private chat with the assistant: everything;
- a Teams chat with other people in it: skills not marked private, this chat's own jobs, and this chat's own
  history. The owner's library and notes are left out by the query itself. When the owner asked and something
  private matched, the result says so, so the model can hand the question to the owner's private chat.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

try:
    from . import audience, names, recall
except ImportError:
    import audience, names, recall  # noqa: E401

log = logging.getLogger("tuned-memory")
CAP = 4000
REBUILD_EVERY = 600
DESCRIPTION = ("Search everything {owners} agents know, in milliseconds: {owners} Claude library (memory, projects, "
               "past conversations), every skill and its reference files, {owners} notes, open jobs and past "
               "chats. Use it before saying you don't have, can't find or don't remember something. Short "
               "queries of distinctive words work best: names, numbers, places, product names.")
SCHEMA = {
    "name": "recall",
    "description": DESCRIPTION,             # a template: schema() fills in the names
    "parameters": {"type": "object", "properties": {
        "query": {"type": "string", "description": "A few distinctive words, e.g. 'property operating manual' or "
                                                    "'deposit 16,000'."},
        "limit": {"type": "integer", "description": "Most results to show (default 8)."}},
        "required": ["query"]},
}
SRC_LABEL = {"job": "open job", "note": "{owners} notes", "skill": "skill", "memory": "Claude memory",
             "projects": "Claude project", "conversations": "past Claude conversation", "live": "Claude live notes",
             "archive": "{owners} archive"}


def schema() -> dict:
    return {**SCHEMA, "description": names.N.say(DESCRIPTION)}


def label(src: str) -> str:
    return names.N.say(SRC_LABEL[src]) if src in SRC_LABEL else src


def _when(t: float) -> str:
    return time.strftime("%d %b %Y", time.localtime(t)) if t else ""


def _short(path: str, home: Path) -> str:
    return "~/" + path[len(str(home)) + 1:] if path.startswith(str(home) + "/") else path


def chat_titles(folder: Path, chat: Optional[str]) -> list[str]:
    """Every conversation title the watcher has recorded for this Teams chat (it changes with the day and model)."""
    if not chat:
        return []
    out = []
    for p in folder.glob("*.jsonl"):
        try:
            with open(p) as f:
                if any(json.loads(l).get("chat") == chat for l in f if l.strip()):
                    out.append(p.stem)
        except (OSError, ValueError):
            continue
    return out


def history(db_path: Path, query: str, titles: Optional[list], limit: int = 5) -> list[dict]:
    """Hermes' own index of past chats. titles=None: every conversation; a list: only those (and their subagents)."""
    if titles is not None and not titles:
        return []
    try:
        db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error:
        return []
    try:
        allowed = ""
        params: list = []
        if titles is not None:
            allowed = ("and m.session_id in (with recursive a(id) as (select id from sessions where title in (%s) "
                       "union select s.id from sessions s join a on s.parent_session_id = a.id) select id from a)"
                       % ",".join("?" * len(titles)))
            params = list(titles)
        for q in recall.fts_queries(query):
            rows = db.execute(
                "select m.session_id, m.role, m.timestamp, snippet(messages_fts, 0, '[', ']', ' … ', 24), s.title "
                "from messages_fts join messages m on m.id = messages_fts.rowid join sessions s on s.id = m.session_id "
                f"where messages_fts match ? and m.role in ('user', 'assistant') {allowed} "
                "order by bm25(messages_fts) limit 60", [q] + params).fetchall()
            if rows:
                seen, out = set(), []
                for sid, role, ts, snip, title in rows:
                    if sid in seen or sid == "tuned-memory-canary":
                        continue
                    seen.add(sid)
                    out.append({"session": sid, "role": role, "t": float(ts or 0), "snippet": snip, "title": title or ""})
                    if len(out) >= limit:
                        break
                return out
        return []
    except sqlite3.Error:
        return []
    finally:
        db.close()


class Recall:
    def __init__(self, guard):
        self.g = guard
        try:
            raw = json.loads(Path(guard.settings_path).read_text())
        except (OSError, ValueError):
            raw = {}
        self.sources = recall.Sources.from_settings(guard.roots, raw)
        self.index = guard.roots.state_dir() / "index.db"

    def run(self, args: dict, session_id: str = "", conversation_id: str = "", **_) -> str:
        t0 = time.time()
        query = str((args or {}).get("query") or "").strip()
        limit = max(1, min(int((args or {}).get("limit") or 8), 15))
        if not recall.words(query):
            return "recall needs a few distinctive words to search for."
        if getattr(self, "lazy", False):
            self.fresh()
        aud = audience.find(self.g.db, self.g.folder, str(session_id or ""), str(conversation_id or ""))
        shared = aud is not None and aud.shared
        chat = (aud.record.get("chat") if aud else None) or None
        found = recall.search(self.index, query, shared, chat, limit, count_hidden=shared and aud.from_owner)
        titles = None if not shared else sorted(set(chat_titles(self.g.folder, chat)) | {aud.title})
        past = history(self.g.db, query, titles)
        return self.format(query, found, past, shared, aud, time.time() - t0)

    def format(self, query, found, past, shared, aud, took) -> str:
        home = self.g.roots.home
        lines = []
        if not self.index.is_file():
            lines.append("(The index of notes and skills is still being built; only chat history was searched.)")
        for i, h in enumerate(found["hits"], 1):
            when = _when(h["mtime"])
            where = "" if h["src"] == "job" else " — " + _short(h["path"], home)
            lines.append(f"{i}. [{label(h['src'])}] {h['title']}{where}" + (f" ({when})" if when else ""))
            lines.append("   " + re.sub(r"\s+", " ", h["snippet"]).strip()[:420])
        if past:
            lines.append("Past chats:")
            for p in past:
                who = names.N.assistant if p["role"] == "assistant" else "message"
                lines.append(f"- {_when(p['t'])}, {who} in {p['title'] or p['session'][:12]}: "
                             + re.sub(r"\s+", " ", p["snippet"]).strip()[:360])
        if shared and found.get("hidden") and aud and aud.from_owner:
            lines.append(names.N.say("{n} more match(es) are in {owners} private notes or library, which can't be "
                                     "shown in this chat. If what {owner} asked needs them, reply with only [[PRIVATE]].",
                                     n=found["hidden"]))
        if not found["hits"] and not past:
            lines.append("No matches. Try other words (a name, a number, a place), or fewer of them, before saying "
                         "it isn't known.")
        head = f'recall "{query}": {len(found["hits"])} result(s), {len(past)} from past chats, {int(took * 1000)} ms'
        body = head + "\n" + "\n".join(lines)
        return body if len(body) <= CAP else body[:CAP - 20].rstrip() + "\n… (more cut)"

    # ------------------------------------------------------------------------------------------ freshness
    def rebuild(self) -> dict:
        return recall.build(self.sources, self.index)

    def fresh(self):
        """Rebuild now if the index is missing or older than REBUILD_EVERY (agents' lazy mode)."""
        try:
            old = time.time() - self.index.stat().st_mtime > REBUILD_EVERY
        except OSError:
            old = True
        if old:
            try:
                self.index.parent.mkdir(parents=True, exist_ok=True)
                self.rebuild()             # recall.build holds its own lock
            except Exception:
                log.exception("tuned-memory: index rebuild failed")

    def start(self, in_gateway: bool):
        """Rebuild every REBUILD_EVERY seconds in the gateway only (once, even after a plugin reload)."""
        if not in_gateway:
            return None
        name = f"tuned-memory-index:{self.index}"
        if any(t.name == name and t.is_alive() for t in threading.enumerate()):
            return None

        def loop():
            time.sleep(5)
            while self.g.gateway_pid() == os.getpid() and Path(__file__).parent.is_dir():
                try:
                    stats = self.rebuild()
                    log.info("tuned-memory: index rebuilt: %s", stats)
                except Exception:
                    log.exception("tuned-memory: index rebuild failed")
                time.sleep(REBUILD_EVERY)
        t = threading.Thread(target=loop, name=name, daemon=True)
        t.start()
        return t

    def touched(self, tool: str, args: dict):
        """After write_file or patch on a note or skill, re-index that file at once."""
        if tool not in ("write_file", "patch", "skill_manage"):
            return
        paths = [args.get("path")] if args.get("path") else []
        for op in args.get("operations") or []:
            if isinstance(op, dict) and op.get("path"):
                paths.append(op["path"])
        for p in paths:
            real = Path(os.path.realpath(os.path.expanduser(str(p))))
            if any(real == n for n in self.sources.notes) or any(root in real.parents for root in self.sources.skills):
                try:
                    recall.reindex(self.sources, self.index, str(real))
                except Exception:
                    log.exception("tuned-memory: re-index of %s failed", real)


AGENT_SCHEMA = {**SCHEMA, "description": (
    "Search this agent's own skills (with their reference files), notes and past chats, in milliseconds. Use it "
    "before saying you don't have, can't find or don't remember something. Short queries of distinctive words work "
    "best: names, numbers, places, product names.")}


def register(ctx, guard):
    r = Recall(guard)
    guard.recall = r
    if guard.role == "agent":
        # No background thread in the shared gateway: the index is rebuilt on a call when it is missing or old.
        r.lazy = True
        ctx.register_tool("recall", "recall", AGENT_SCHEMA, r.run, description=AGENT_SCHEMA["description"], emoji="🔎")
        return r
    full = schema()
    ctx.register_tool("recall", "recall", full, r.run, description=full["description"], emoji="🔎")
    if guard.beats:
        guard.when_gateway(lambda: r.start(True), "index")
    return r
