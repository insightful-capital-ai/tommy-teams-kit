"""Tying each tool call to its own turn's audience record."""

import json
import sqlite3
import tempfile
import time
from pathlib import Path

import audience
from names import SESSION_PREFIX as PFX

T0 = 1_800_000_000.0


def _world():
    d = Path(tempfile.mkdtemp(prefix="tm-aud-"))
    db = d / "state.db"
    con = sqlite3.connect(db)
    con.executescript("""create table sessions (id text primary key, title text, parent_session_id text, started_at real);
                         create table messages (id integer primary key, session_id text, role text, content text, timestamp real);""")
    con.execute("insert into sessions values ('root', ?, null, ?)", (PFX + "f-aaaa", T0))
    con.execute("insert into sessions values ('sub', 'Subagent: x', 'root', ?)", (T0 + 15,))
    con.execute("insert into sessions values ('late', 'review', 'root', ?)", (T0 + 25,))
    con.execute("insert into sessions values ('ownercli', 'My dashboard chat', null, ?)", (T0,))
    con.execute("insert into messages (session_id, role, content, timestamp) values ('root', 'user', 'turn one from Alex', ?)", (T0 + 10,))
    con.execute("insert into messages (session_id, role, content, timestamp) values ('root', 'user', 'turn two from Sam', ?)", (T0 + 20,))
    con.commit(); con.close()
    folder = d / "audience"; folder.mkdir()
    recs = [{"t": T0 + 10, "msg": "1", "private": False, "sender_is_owner": True, "prompt_sha": audience.fingerprint("turn one from Alex")},
            {"t": T0 + 20, "msg": "2", "private": False, "sender_is_owner": False, "prompt_sha": audience.fingerprint("turn two from Sam ")}]
    (folder / (PFX + "f-aaaa.jsonl")).write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    return db, folder


def test_not_teams_is_never_limited():
    db, folder = _world()
    assert audience.find(db, folder, "ownercli", "ownercli", now=T0 + 30) is None


def test_main_session_uses_latest_turn():
    db, folder = _world()
    a = audience.find(db, folder, "root", "root", now=T0 + 21)
    assert a.record["msg"] == "2" and a.shared and not a.from_owner and a.reason == "matched its turn"


def test_subagent_tied_to_its_own_turn():
    db, folder = _world()
    a = audience.find(db, folder, "sub", "root", now=T0 + 40)     # started during Alex's turn, runs on after Sam wrote
    assert a.record["msg"] == "1" and a.from_owner, a


def test_late_review_cannot_loosen_but_later_stricter_applies():
    db, folder = _world()
    a = audience.find(db, folder, "late", "root", now=T0 + 40)    # started after Sam's message: Sam's audience
    assert a.record["msg"] == "2" and not a.from_owner


def test_parent_walk_without_conversation_id():
    db, folder = _world()
    a = audience.find(db, folder, "sub", "", now=T0 + 40)
    assert a is not None and a.title == PFX + "f-aaaa" and a.record["msg"] == "1"


def test_missing_records_are_strictest():
    db, folder = _world()
    (folder / (PFX + "f-aaaa.jsonl")).unlink()
    a = audience.find(db, folder, "root", "root", now=T0 + 21)
    assert a.shared and not a.from_owner and a.reason == "no audience record"


def test_no_exact_match_takes_strictest_nearby():
    db, folder = _world()
    p = folder / (PFX + "f-aaaa.jsonl")
    p.write_text(json.dumps({"t": T0 + 19, "private": True, "sender_is_owner": True, "prompt_sha": "x"}) + "\n"
                 + json.dumps({"t": T0 + 21, "private": False, "sender_is_owner": False, "prompt_sha": "y"}) + "\n")
    a = audience.find(db, folder, "root", "root", now=T0 + 22)
    assert not a.from_owner and a.shared


def test_owner_private_is_unlimited():
    db, folder = _world()
    p = folder / (PFX + "f-aaaa.jsonl")
    p.write_text(json.dumps({"t": T0 + 20, "private": True, "sender_is_owner": True, "prompt_sha": audience.fingerprint("turn two from Sam")}) + "\n")
    a = audience.find(db, folder, "root", "root", now=T0 + 22)
    assert a.owner_private and not a.shared


def test_unknown_session_strict_only_while_teams_busy():
    db, folder = _world()
    assert audience.find(db, folder, "nope", "nope", now=time.time()).shared     # records just written: busy
    assert audience.find(db, folder, "nope", "nope", now=time.time() + 3600) is None


def test_broken_database_is_strictest():
    _, folder = _world()
    a = audience.find(Path("/nonexistent/state.db"), folder, "root", "root")
    assert a.shared and not a.from_owner
