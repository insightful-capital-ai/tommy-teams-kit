"""MEMORY.md as an index, behind memory.index (off by default)."""

import json
import os
import tempfile
from pathlib import Path

import memory_index as mi
import paths
import recall

OLD = "Alex's partner is Robin.\n§\nTaildrop: send files to the Mac mini with SECRETWORD.\n§\nRiley is the bookkeeper."
NOTES = "[family robin] [private] PRIVTOPIC fact. (1 Dec 2026)\n"


def _world(setting="off"):
    base = Path(os.path.realpath(tempfile.mkdtemp(prefix="tm-memidx-", dir="/private/tmp")))
    home = base / "home"; hermes = home / ".hermes"
    for rel, text in {"memories/MEMORY.md": OLD, "standing-instructions.md": NOTES,
                      "skills/email/triage/SKILL.md": "---\nname: triage\n---\nx",
                      "skills/claude-projects/proj-ceo/SKILL.md": "---\nname: proj-ceo\n---\nx",
                      "skills/claude-projects/proj-brand/SKILL.md": "---\nname: proj-brand\nshared: true\n---\nx",
                      "skills/claude-projects/proj-family/SKILL.md": "---\nname: proj-family\nprivate: true\n---\nx",
                      "skills/claude-projects/proj-tracking-owner-only/SKILL.md": "---\nname: t\n---\nx"}.items():
        p = hermes / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text)
    roots = paths.Roots(home, hermes, home / "teams-watcher", base / "state", base / "chats")
    settings = base / "settings.json"
    settings.write_text(json.dumps({"memory": {"index": setting}}))
    return roots, settings, base


def test_index_is_pointers_only():
    roots, settings, _ = _world()
    idx = mi.build(roots)
    assert len(idx) <= mi.LIMIT and idx.count(mi.DELIM) >= 2
    assert "recall" in idx and "standing-instructions.md" in idx and "email" in idx and "proj-brand" in idx
    # MEMORY.md reaches every turn, groups included: Claude projects are named only when marked shared.
    for leak in ("PRIVTOPIC", "family robin", "proj-ceo", "proj-family", "owner-only", "Robin", "SECRETWORD"):
        assert leak not in idx, leak


def test_off_by_default_changes_nothing():
    roots, settings, base = _world("off")
    before = {p: p.read_bytes() for p in (roots.hermes / "memories/MEMORY.md", roots.hermes / "standing-instructions.md")}
    assert mi.apply(settings, roots) == {"done": False, "why": "memory.index is off"}
    (base / "none.json").write_text("{}")
    assert mi.apply(base / "none.json", roots)["done"] is False
    assert all(p.read_bytes() == b for p, b in before.items())
    assert not list((roots.hermes / "memories").glob("MEMORY.md.before-index-*"))


def test_apply_moves_entries_to_private_notes_and_keeps_a_backup():
    roots, settings, _ = _world("on")
    out = mi.apply(settings, roots)
    assert out["done"] and out["moved"] == 3
    mem = roots.hermes / "memories/MEMORY.md"
    assert mem.read_text() == mi.build(roots)
    backup = Path(out["backup"])
    assert backup.read_text() == OLD and oct(backup.stat().st_mode & 0o777) == "0o600"
    notes = (roots.hermes / "standing-instructions.md").read_text()
    assert notes.startswith(NOTES) and "[memory] [private] Taildrop: send files to the Mac mini with SECRETWORD." in notes
    entries = list(recall.note_entries(roots.hermes / "standing-instructions.md"))
    assert sum(1 for e in entries if "Robin" in e["text"] or "SECRETWORD" in e["text"]) == 2
    assert all(e["private"] == 1 for e in entries)                     # moved facts stay owner-only
    assert mi.apply(settings, roots) == {"done": False, "why": "already the index"}


def test_propose_reads_only():
    roots, settings, base = _world("off")
    mem = roots.hermes / "memories/MEMORY.md"; before = mem.read_bytes()
    out = base / "proposal.md"
    res = mi.propose(roots, out)
    text = out.read_text()
    assert res["entries"] == 3 and "3 entries" in text and mi.build(roots).split(mi.DELIM)[0] in text
    assert "SECRETWORD" not in text and "Robin" not in text            # today's entries are counted, not copied
    assert mem.read_bytes() == before
