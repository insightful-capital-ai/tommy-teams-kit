"""MEMORY.md as an index. Behind the setting memory.index, off by default.

Hermes puts MEMORY.md into every one of the owner's prompts, group chats included, and caps it (2,600 characters by
default, and easily full). As an index it says where things live rather than holding the facts: the facts move into the
notes file, which has no size limit, is searched by recall, and keeps them owner-only ([private]).

- build(roots) gives the index text. Pointers only: no note topics or facts, since it reaches chats with others.
- apply(settings_path) runs only when memory.index is "on". It backs up MEMORY.md, moves each of its entries into
  the notes file as a [memory] [private] line, then writes the index. Nothing else is touched; raising
  memory_char_limit is a go-live config step for the admin.

python3 -I memory_index.py propose OUT.md    writes a proposal for the owner to read (changes nothing)
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

try:
    from . import names, paths, recall
except ImportError:          # run as a script or by the tests, never inside Hermes
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import names, paths, recall  # noqa: E401

DELIM = "\n§\n"                 # Hermes' memory entry separator (tools/memory_tool_store.py ENTRY_DELIMITER)
LIMIT = 2400                    # leaves room under today's 2,600 limit for Hermes' own additions


def _skill_private(skill_md: Path) -> bool:
    """Same rule as recall and the guard. An unreadable skill is left out of the index."""
    if not skill_md.is_file():
        return True
    return recall.skill_private(skill_md, recall.PRIVATE_SKILL_DIRS)


def build(roots: paths.Roots) -> str:
    skills = roots.hermes / "skills"
    areas = sorted(p.name for p in skills.iterdir() if p.is_dir() and not p.name.startswith(".")) if skills.is_dir() else []
    projects = []
    proj = skills / "claude-projects"
    if proj.is_dir():
        own = re.escape(names.N.owner_slug) + "-only|" if names.N.owner_slug else ""
        projects = sorted(p.name for p in proj.iterdir() if (p / "SKILL.md").is_file() and not _skill_private(p / "SKILL.md")
                          and not re.search(own + r"owner-only|private|personal", p.name, re.I))
    entries = [
        "This memory is an index: it says where things live. Facts are kept in the notes file "
        "(~/.hermes/standing-instructions.md), one per line under a topic, and the recall tool searches them with "
        "everything else in milliseconds. Before saying you don't have, don't remember or can't find something, "
        "run recall.",
        names.N.say("Where to look: recall for notes, skills (with their reference files), {owners} Claude library, "
                    "open jobs and past chats. skills_list and skill_view for procedures. A new fact goes into the "
                    "notes, not into this memory; a new procedure goes into a skill (the skill-builder skill sorts "
                    "which)."),
    ]
    if areas:
        entries.append("Skill areas: " + ", ".join(areas) + ".")
    if projects:
        line = names.N.say("{Owners} Claude projects, kept as skills under claude-projects: ")
        for i, p in enumerate(projects):
            add = ("" if i == 0 else ", ") + p
            if len(DELIM.join(entries)) + len(line) + len(add) + len(DELIM) + 1 > LIMIT:
                line += ", and more (skills_list shows them all)"
                break
            line += add
        entries.append(line + ".")
    return DELIM.join(entries)


def current_entries(memory_md: Path) -> list[str]:
    try:
        text = memory_md.read_text(errors="replace")
    except OSError:
        return []
    return [e.strip() for e in text.split("§") if e.strip()]


def _setting(settings_path: Path) -> str:
    try:
        raw = json.loads(Path(settings_path).read_text())
    except (OSError, ValueError):
        return "off"
    return str((raw.get("memory", {}) or {}).get("index", "off")).lower()


def apply(settings_path: Path, roots: paths.Roots | None = None, notes: Path | None = None) -> dict:
    """Make MEMORY.md the index. Refuses unless memory.index is "on". Returns what it did."""
    if _setting(settings_path) != "on":
        return {"done": False, "why": "memory.index is off"}
    roots = roots or paths.Roots.from_settings(json.loads(Path(settings_path).read_text()).get("roots", {}))
    memory_md = roots.hermes / "memories" / "MEMORY.md"
    notes = notes or roots.hermes / "standing-instructions.md"
    index = build(roots)
    old = current_entries(memory_md)
    if old and DELIM.join(old) == index:
        return {"done": False, "why": "already the index"}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = memory_md.with_name(f"MEMORY.md.before-index-{stamp}")
    if memory_md.exists():
        shutil.copy2(memory_md, backup)
        os.chmod(backup, 0o600)
    day = time.strftime("%d %b %Y").lstrip("0")
    with open(notes, "a") as f:
        for e in old:
            f.write(f"[memory] [private] {' '.join(e.split())} ({day})\n")
    memory_md.parent.mkdir(parents=True, exist_ok=True)
    tmp = memory_md.with_suffix(".tmp")
    tmp.write_text(index)
    os.replace(tmp, memory_md)
    return {"done": True, "moved": len(old), "backup": str(backup) if old else "", "chars": len(index)}


def propose(roots: paths.Roots, out: Path) -> dict:
    """A file for the owner to read before memory.index is switched on. Reads only; writes only *out*."""
    index = build(roots)
    memory_md = roots.hermes / "memories" / "MEMORY.md"
    old = current_entries(memory_md)
    size = memory_md.stat().st_size if memory_md.exists() else 0
    n = names.N
    body = [
        f"# Proposal: {n.assistants} memory as an index",
        "",
        f"For {n.owner} to approve. Nothing changes until {n.admin} switches on `memory.index`.",
        "",
        "## What changes",
        "",
        f"- Today `MEMORY.md` holds {len(old)} entries in {size:,} characters, against a 2,600-character limit. When it "
        f"is full, new things {n.assistant} is asked to remember can fail to save.",
        f"- Those {len(old)} entries move, word for word, into the notes file as private lines (`[memory] [private] …`). "
        f"Recall still finds them, and only {n.owner} sees them. A dated backup of `MEMORY.md` is kept.",
        "- `MEMORY.md` becomes the index below. It goes into every prompt, group chats included, so it holds pointers "
        "only: no facts and no note topics.",
        f"- At go-live {n.admin} also raises `memory_char_limit` from 2,600 to 5,000, so the index never fills up.",
        "",
        f"## The index ({len(index):,} characters)",
        "",
        "Entries are separated by `§`, as Hermes stores them.",
        "",
        "```",
        index.replace(DELIM, "\n§\n"),
        "```",
        "",
    ]
    out.write_text("\n".join(body))
    return {"entries": len(old), "chars": len(index), "out": str(out)}


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "propose":
        print(json.dumps(propose(paths.Roots.from_env(), Path(sys.argv[2]))))
    else:
        print(__doc__)
