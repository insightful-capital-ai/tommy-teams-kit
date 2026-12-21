"""Who a tool call is working for, read from the watcher's audience records.

The Teams watcher appends one record to <watcher folder>/audience/<title>.jsonl before every call to the owner's
own Hermes, with a fingerprint of the exact text it sent. On each tool call the guard:

1. finds the call's conversation title (the root session's title; subagents and background reviews share the
   root's conversation_id);
2. only a title starting with the watcher's session prefix (names.SESSION_PREFIX) is a Teams conversation;
   everything else (the dashboard, the phone, the terminal, cron, other profiles) is the owner's own and is never
   limited;
3. finds the turn the call belongs to: the root conversation's latest user message at the time the calling session
   started (a subagent or review) or now (the main session, which the watcher runs one turn at a time);
4. picks the record whose fingerprint matches that message. A later message cannot loosen a call, because a
   call is tied to its own turn. If no record matches, the strictest record written around that time is used;
   if there is none, the strictest case.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

try:
    from . import names
except ImportError:
    import names

STRICTEST = {"kind": "unknown", "private": False, "owner_present": False, "sender_is_owner": False, "members": [],
             "confidential": False, "msg": None}


@dataclass
class Audience:
    title: str
    record: dict = field(default_factory=lambda: dict(STRICTEST))
    reason: str = ""

    @property
    def owner_private(self) -> bool:
        """The owner's own one-to-one chat with the assistant, and the owner sent this turn: nothing is limited."""
        return bool(self.record.get("private") and self.from_owner)

    @property
    def shared(self) -> bool:
        return not self.owner_private

    @property
    def from_owner(self) -> bool:
        return names.N.sender_is_owner(self.record)


def strictness(rec: dict) -> int:
    """Higher is stricter: the owner's private chat 0, the owner in a shared chat 1, anyone else 2."""
    owner = names.N.sender_is_owner(rec)
    if rec.get("private") and owner:
        return 0
    return 1 if owner else 2


def fingerprint(text: str) -> str:
    return hashlib.sha256(str(text or "").strip().encode()).hexdigest()


def _connect(db_path: Path):
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2)
    con.row_factory = sqlite3.Row
    return con


def conversation_title(con, session_id: str, conversation_id: str) -> tuple[str, Optional[str], bool]:
    """(root session id, its title, found). Climbs parent links to the top, since subagents and reviews have
    titles of their own."""
    cur, seen, row = conversation_id or session_id, set(), None
    while cur and cur not in seen:
        seen.add(cur)
        r = con.execute("select id, title, parent_session_id from sessions where id=?", (cur,)).fetchone()
        if r is None:
            break
        row, cur = r, r["parent_session_id"]
    if row is None:
        return conversation_id or session_id, None, False
    return row["id"], row["title"], True


def teams_busy(folder: Path, within: float = 600, now: Optional[float] = None) -> bool:
    """True when the watcher wrote an audience record in the last *within* seconds."""
    now = time.time() if now is None else now
    try:
        return any(now - p.stat().st_mtime <= within for p in folder.glob("*.jsonl"))
    except OSError:
        return True


def is_teams_title(title: Optional[str]) -> bool:
    return names.N.is_teams_title(title)


def records(folder: Path, title: str) -> list[dict]:
    path = folder / (re.sub(r"[^A-Za-z0-9._-]", "_", title) + ".jsonl")
    try:
        with open(path) as f:
            out = []
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue
            return out
    except OSError:
        return []


def find(db_path: Path, folder: Path, session_id: str, conversation_id: str = "",
         now: Optional[float] = None) -> Optional[Audience]:
    """The audience of one tool call, or None when the call is not in a Teams conversation (never limited).
    Any failure inside a Teams conversation gives the strictest audience."""
    now = time.time() if now is None else now
    try:
        con = _connect(db_path)
    except sqlite3.Error:
        return Audience("?", dict(STRICTEST), "Hermes' database could not be opened")
    try:
        root, title, found = conversation_title(con, session_id, conversation_id)
        if not found:      # not in Hermes' record yet: strictest while a Teams turn may be running
            return Audience("?", dict(STRICTEST), "session not found") if teams_busy(folder, now=now) else None
        if not is_teams_title(title):
            return None
        at = now
        if session_id and session_id != root:
            row = con.execute("select started_at from sessions where id=?", (session_id,)).fetchone()
            at = float(row["started_at"]) if row and row["started_at"] else now
        msg = con.execute("select content, timestamp from messages where session_id=? and role='user' "
                          "and timestamp<=? order by timestamp desc limit 1", (root, at + 1)).fetchone()
    except sqlite3.Error as e:
        return Audience("?", dict(STRICTEST), f"database error: {e}")
    finally:
        con.close()
    recs = records(folder, title)
    if not recs:
        return Audience(title, dict(STRICTEST), "no audience record")
    if msg is not None:
        fp = fingerprint(msg["content"])
        hits = [r for r in recs if r.get("prompt_sha") == fp]
        if hits:
            return Audience(title, max(hits, key=strictness), "matched its turn")
        ts = float(msg["timestamp"] or 0)
        near = [r for r in recs if abs(float(r.get("t") or 0) - ts) <= 120]
        if near:
            return Audience(title, max(near, key=strictness), "no exact match: strictest record near its turn")
    return Audience(title, dict(STRICTEST), "its turn could not be found")
