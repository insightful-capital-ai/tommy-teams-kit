"""Recall and its index, with the audience filter."""

import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path

import audience
import paths
import recall
import recall_tool
from names import SESSION_PREFIX as PFX

CHAT_A, CHAT_B = "19:group-a@thread.v2", "19:group-b@thread.v2"


def _world():
    base = Path(os.path.realpath(tempfile.mkdtemp(prefix="tm-recall-", dir="/private/tmp")))
    home = base / "home"
    lib = home / "ClaudeLibrary"
    files = {
        lib / "memory/finance.md": "# Finance\n\nThe Northwind deposit CANARYLIB of 16,000 dollars was paid on 17 Dec.",
        lib / "projects/ops.json": json.dumps({"name": "ops", "notes": ["Fleet servicing schedule for the vans"]}),
        lib / "staff/other.md": "Not indexed: staff folder ZEBRAWORD.",
        home / ".hermes/standing-instructions.md": "- The Property Operating Manual is in SharePoint > Ops > Manuals.\n",
        home / ".hermes/skills/ceo/SKILL.md": "---\nname: ceo\n---\nStrategy work.",
        home / ".hermes/skills/ceo/references/profileworks.md": "# Interpreting Profiles\n\nProfileWorks: how to read these reports.",
        home / ".hermes/skills/secret/SKILL.md": "---\nname: secret\nprivate: true\n---\nPayroll codes BANANAWORD.",
        home / "teams-watcher/state.json": json.dumps({"todo": {CHAT_A: [{"n": 1, "text": "Chase the plumber quote", "at": 1}],
                                                             CHAT_B: [{"n": 2, "text": "Chase the roofer quote", "at": 2}]}}),
    }
    for p, text in files.items():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    roots = paths.Roots(home, home / ".hermes", home / "teams-watcher", base / "state", base / "chats")
    src = recall.Sources.from_settings(roots, {})
    idx = base / "state/index.db"
    stats = recall.build(src, idx)
    return roots, src, idx, stats, base


def _paths(res):
    return [h["path"] for h in res["hits"]]


def test_build_counts_and_mode():
    roots, src, idx, stats, _ = _world()
    assert stats["docs"] == 8, stats      # 2 jobs, notes (untagged: one owner-only document), 3 skill files, 2 library files
    assert oct(idx.stat().st_mode & 0o777) == "0o600"


def test_owner_finds_everything():
    roots, src, idx, *_ = _world()
    assert any("finance.md" in p for p in _paths(recall.search(idx, "Northwind deposit", shared=False)))
    assert any("standing-instructions" in p for p in _paths(recall.search(idx, "property manual", shared=False)))
    assert any("profileworks.md" in p for p in _paths(recall.search(idx, "ProfileWorks how to read these", shared=False)))
    assert _paths(recall.search(idx, "ZEBRAWORD", shared=False)) == []


def test_shared_never_reads_private_rows():
    roots, src, idx, *_ = _world()
    for q in ("CANARYLIB", "Northwind deposit", "property manual", "BANANAWORD payroll", "fleet servicing"):
        res = recall.search(idx, q, shared=True, chat=CHAT_A)
        assert res["hits"] == [], (q, res)
    assert any("profileworks.md" in p for p in _paths(recall.search(idx, "ProfileWorks", shared=True, chat=CHAT_A)))


def test_jobs_only_in_their_chat():
    roots, src, idx, *_ = _world()
    a = recall.search(idx, "chase quote", shared=True, chat=CHAT_A)
    assert [h["title"] for h in a["hits"]] == ["open job #1"]
    assert len(recall.search(idx, "chase quote", shared=False)["hits"]) == 2


def test_hidden_count_only_when_asked():
    roots, src, idx, *_ = _world()
    assert recall.search(idx, "Northwind deposit", shared=True, chat=CHAT_A, count_hidden=True)["hidden"] == 1
    assert recall.search(idx, "Northwind deposit", shared=True, chat=CHAT_A)["hidden"] == 0


def test_long_query_falls_back_to_any_word():
    roots, src, idx, *_ = _world()
    res = recall.search(idx, "where did I put the property operating manual for the warehouse in brisbane", shared=False)
    assert any("standing-instructions" in p for p in _paths(res)) and " OR " in res["query"]


def test_punctuation_and_money_are_safe():
    roots, src, idx, *_ = _world()
    for q in ('"$16,000" deposit', "NEAR(a b)", "a AND OR NOT", "northwind*", "col:umn", "'; drop table docs; --"):
        recall.search(idx, q, shared=False)          # never raises
    assert any("finance.md" in p for p in _paths(recall.search(idx, "$16,000 deposit", shared=False)))


def test_reindex_one_file():
    roots, src, idx, *_ = _world()
    notes = roots.hermes / "standing-instructions.md"
    notes.write_text(notes.read_text() + "- The gate code for the Brisbane warehouse is kept by Riley.\n")
    assert not any("standing-instructions" in p for p in _paths(recall.search(idx, "gate code warehouse", shared=False)))
    assert recall.reindex(src, idx, str(notes))
    assert any("standing-instructions" in p for p in _paths(recall.search(idx, "gate code warehouse", shared=False)))
    skill = roots.hermes / "skills/ceo/references/new.md"
    skill.write_text("Quarterly offsite agenda template")
    assert recall.reindex(src, idx, str(skill))
    assert _paths(recall.search(idx, "offsite agenda", shared=True, chat=CHAT_A))


def _state_db(base: Path) -> Path:
    db = base / "state.db"
    con = sqlite3.connect(db)
    con.executescript("""create table sessions (id text primary key, title text, parent_session_id text, started_at real);
        create table messages (id integer primary key, session_id text, role text, content text, timestamp real, tool_calls text);
        create virtual table messages_fts using fts5(content, tool_name, tool_calls);""")
    rows = [("sA", PFX + "f-aaaa", None), ("sA2", PFX + "f-aaa2", None), ("sB", PFX + "f-bbbb", None),
            ("sJ", PFX + "f-owner", None), ("sub", "Subagent", "sA")]
    con.executemany("insert into sessions values (?,?,?,0)", rows)
    msgs = [(1, "sA", "assistant", "We agreed the Northwind deposit is 16,000 dollars."),
            (2, "sB", "user", "The Northwind deposit is GROUPBSECRET."),
            (3, "sJ", "user", "My Northwind deposit note for myself."),
            (4, "sub", "assistant", "Subagent found the Northwind deposit receipt."),
            (5, "sA2", "user", "Yesterday's Northwind deposit chat."),
            (6, "sA", "user", "hello there")]
    for i, sid, role, text in msgs:
        con.execute("insert into messages values (?,?,?,?,?,null)", (i, sid, role, text, time.time()))
        con.execute("insert into messages_fts(rowid, content, tool_name, tool_calls) values (?,?,'','')", (i, text))
    con.commit(); con.close()
    return db


class _G:
    pass


def _tool(world, rec):
    roots, src, idx, stats, base = world
    db = _state_db(base)
    folder = roots.watcher / "audience"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (PFX + "f-aaaa.jsonl")).write_text(json.dumps({**rec, "chat": CHAT_A, "t": time.time(),
                                                           "prompt_sha": audience.fingerprint("hello there")}) + "\n")
    (folder / (PFX + "f-aaa2.jsonl")).write_text(json.dumps({"chat": CHAT_A}) + "\n")      # same chat, earlier day
    (folder / (PFX + "f-bbbb.jsonl")).write_text(json.dumps({"chat": CHAT_B}) + "\n")
    g = _G()
    g.roots, g.db, g.folder, g.settings_path = roots, db, folder, base / "none.json"
    r = recall_tool.Recall(g)
    r.index = idx
    return r


def test_tool_owner_private_sees_all_history():
    r = _tool(_world(), {"private": True, "sender_is_owner": True})
    out = r.run({"query": "Northwind deposit"}, session_id="sA", conversation_id="sA")
    assert "finance.md" in out and "GROUPBSECRET" in out and "for myself" in out


def test_tool_shared_sees_only_its_chat():
    r = _tool(_world(), {"private": False, "sender_is_owner": False})
    out = r.run({"query": "Northwind deposit"}, session_id="sA", conversation_id="sA")
    assert "16,000" in out and "Yesterday" in out and "Subagent found" in out
    for leak in ("CANARYLIB", "finance.md", "GROUPBSECRET", "for myself", "[[PRIVATE]]"):
        assert leak not in out, (leak, out)


def test_tool_shared_owner_is_told_to_hand_off():
    r = _tool(_world(), {"private": False, "sender_is_owner": True})
    out = r.run({"query": "Northwind deposit"}, session_id="sA", conversation_id="sA")
    assert "[[PRIVATE]]" in out and "CANARYLIB" not in out and "finance.md" not in out


def test_tool_output_capped_and_no_matches_line():
    r = _tool(_world(), {"private": True, "sender_is_owner": True})
    assert "No matches" in r.run({"query": "xylophone quartz"}, session_id="sA", conversation_id="sA")
    long = r.format("q", {"hits": [{"path": "/x", "src": "memory", "title": "t" * 100, "mtime": 0, "snippet": "s" * 900}] * 15,
                          "hidden": 0}, [], False, None, 0.01)
    assert len(long) <= recall_tool.CAP


def test_tool_no_audience_record_is_strict():
    r = _tool(_world(), {"private": True, "sender_is_owner": True})
    (r.g.folder / (PFX + "f-aaaa.jsonl")).unlink()
    out = r.run({"query": "Northwind deposit"}, session_id="sA", conversation_id="sA")
    assert "CANARYLIB" not in out and "finance.md" not in out and "GROUPBSECRET" not in out and "for myself" not in out


def test_tool_outside_teams_sees_all():
    world = _world()
    r = _tool(world, {"private": False, "sender_is_owner": False})
    con = sqlite3.connect(r.g.db)
    con.execute("insert into sessions values ('dash', 'Dashboard chat', null, 0)")
    con.commit(); con.close()
    out = r.run({"query": "Northwind deposit"}, session_id="dash", conversation_id="dash")
    assert "finance.md" in out and "GROUPBSECRET" in out


# ---------------------------------------------------------------- item 8: scope tags on notes, and the topics line
NOTES = """# Alex's notes
[family robin] [private] Robin's birthday is 14 March, PRIVWORD. (20 Dec 2026)
[office wifi] [shared] The office wifi is on the label under the router, SHAREWORD. (20 Dec 2026)
[northwind lease] [chat:19:group-a@thread.v2] The Northwind lease ends in June, CHATAWORD. (20 Dec 2026)
[water bill] Old untagged fact, OLDWORD. (1 Dec 2026)
[teams-rule all] Keep replies short.
free text line FREEWORD
"""


def _notes_world():
    roots, src, idx, stats, base = _world()
    (roots.hermes / "standing-instructions.md").write_text(NOTES)
    recall.build(src, idx)
    return roots, src, idx


def test_note_scopes_in_recall():
    roots, src, idx = _notes_world()
    find = lambda q, **kw: _paths(recall.search(idx, q, **kw))
    for w in ("PRIVWORD", "SHAREWORD", "CHATAWORD", "OLDWORD", "FREEWORD"):
        assert find(w, shared=False), w                                   # the owner: everything
    assert find("SHAREWORD", shared=True, chat=CHAT_B)                    # shared: any chat
    assert find("CHATAWORD", shared=True, chat=CHAT_A)                    # its own chat
    for w in ("PRIVWORD", "OLDWORD", "FREEWORD"):
        assert find(w, shared=True, chat=CHAT_A) == [], w                 # untagged and private: the owner only
    assert find("CHATAWORD", shared=True, chat=CHAT_B) == []              # another chat's note
    r = recall.search(idx, "CHATAWORD", shared=True, chat=CHAT_B, count_hidden=True)
    assert r["hidden"] == 1


def test_note_reindex_replaces_entries():
    roots, src, idx = _notes_world()
    note = roots.hermes / "standing-instructions.md"
    note.write_text(NOTES.replace("SHAREWORD", "NEWSHARE"))
    assert recall.reindex(src, idx, str(note))
    assert _paths(recall.search(idx, "SHAREWORD", shared=False)) == []
    assert _paths(recall.search(idx, "NEWSHARE", shared=True, chat=CHAT_B))
    db = sqlite3.connect(idx)
    assert db.execute("select count(*) from docs where src = 'note'").fetchone()[0] == 6     # 5 entries + the rest


def test_topics_line():
    roots, src, idx = _notes_world()
    line = recall.topics(roots.hermes / "standing-instructions.md")
    assert line.startswith("Topics in your notes") and "water bill" in line and "teams-rule" not in line
    assert line.index("water bill") < line.index("family robin")         # newest first
    assert len(recall.topics(roots.hermes / "standing-instructions.md", limit=70)) <= 70
    assert recall.topics(roots.hermes / "missing.md") == ""


def test_alias_note_finds_a_file_by_owners_own_name_for_it():
    """The ProfileWorks miss: the file never says "ProfileWorks". A note with the owner's words as its topic finds it, first,
    and stays hidden in a chat with other people."""
    base = Path(os.path.realpath(tempfile.mkdtemp(prefix="tm-alias-", dir="/private/tmp")))
    skill = base / "skills/proj-ceo/references/Personality_and_Operating_Style.md"
    skill.parent.mkdir(parents=True); (skill.parent.parent / "SKILL.md").write_text("---\nname: proj-ceo\n---\nCEO")
    skill.write_text("# Personality and operating style\nAlex's psychometric results and how to read them. " + "profile " * 3)
    for i in range(6):
        (base / f"skills/proj-hr/references/profile_{i}.md").parent.mkdir(parents=True, exist_ok=True)
        (base / f"skills/proj-hr/references/profile_{i}.md").write_text(f"Candidate {i} profile, ProfileWorks invoice {i}.")
    (base / "skills/proj-hr/SKILL.md").write_text("---\nname: proj-hr\n---\nHR")
    notes = base / "notes.md"
    src = recall.Sources(library=None, skills=[base / "skills"], notes=[notes], jobs=None)
    idx = base / "index.db"
    notes.write_text("")
    recall.build(src, idx)
    assert not any("Personality" in h["title"] for h in recall.search(idx, "ProfileWorks guide", False)["hits"])
    notes.write_text("[profileworks guide profile] [private] Alex's ProfileWorks profile is "
                     "Personality_and_Operating_Style.md in proj-ceo. (20 Dec 2026)\n")
    recall.reindex(src, idx, str(notes))
    hits = recall.search(idx, "ProfileWorks guide", False)["hits"]
    assert hits[0]["src"] == "note" and "Personality_and_Operating_Style" in hits[0]["snippet"], hits[0]
    assert not any(h["src"] == "note" for h in recall.search(idx, "ProfileWorks guide", True, "c-group")["hits"])


def _projects_world(extra=None):
    base = Path(os.path.realpath(tempfile.mkdtemp(prefix="tm-proj-", dir="/private/tmp")))
    home = base / "home"
    sk = home / ".hermes/skills"
    files = {
        sk / "claude-projects/cfo/SKILL.md": "---\nname: cfo\n---\nCashflow notes CFOWORD.",
        sk / "claude-projects/cfo/references/hr.md": "# HR\n\nSalary bands HRWORD.",
        sk / "claude-projects/brand/SKILL.md": "---\nname: brand\nshared: true\n---\nBrand voice BRANDWORD.",
        sk / "acme/leads/SKILL.md": "---\nname: leads\n---\nLead follow-up LEADWORD.",
    }
    for p, text in files.items():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    roots = paths.Roots(home, home / ".hermes", home / "teams-watcher", base / "state", base / "chats")
    src = recall.Sources.from_settings(roots, extra or {})
    idx = base / "state/index.db"
    recall.build(src, idx)
    return idx


def test_claude_project_skills_are_owner_only_unless_marked_shared():
    idx = _projects_world()
    for word in ("CFOWORD", "HRWORD"):                       # the skill and its reference files
        assert _paths(recall.search(idx, word, shared=True, chat=CHAT_A)) == [], word
        assert _paths(recall.search(idx, word, shared=False)), word      # the owner still finds them
    assert _paths(recall.search(idx, "BRANDWORD", shared=True, chat=CHAT_A))     # marked shared
    assert _paths(recall.search(idx, "LEADWORD", shared=True, chat=CHAT_A))      # other folders: as before


def test_private_skill_dirs_setting_can_widen_or_clear_the_wall():
    idx = _projects_world({"recall": {"private_skill_dirs": []}})
    assert _paths(recall.search(idx, "CFOWORD", shared=True, chat=CHAT_A))
    idx = _projects_world({"recall": {"private_skill_dirs": ["claude-projects", "acme"]}})
    assert _paths(recall.search(idx, "LEADWORD", shared=True, chat=CHAT_A)) == []
    assert _paths(recall.search(idx, "LEADWORD", shared=False))


def test_unreadable_skill_in_a_walled_folder_is_owner_only():
    missing = Path("/private/tmp/tm-nope/claude-projects/x/SKILL.md")
    assert recall.skill_private(missing, ("claude-projects",)) is True
    assert recall.skill_private(missing, ()) is False
