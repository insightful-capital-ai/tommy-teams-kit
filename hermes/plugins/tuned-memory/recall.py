"""Fast recall over what the owner's agents know: one SQLite full-text index, rebuilt in full every few minutes.

Sources (each row carries who may see it):
- open jobs from the Teams watcher's state.json          seen in their own chat, and by the owner
- the owner's notes (standing-instructions.md)           the owner only
- every skill, SKILL.md and reference files              everyone, unless the skill is marked private
- ~/ClaudeLibrary: memory, projects, conversations, live, archive    the owner only
Teams and dashboard chat history is searched in Hermes' own index (state.db), in recall_tool.py.

Standard library only. Nothing here imports Hermes.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

try:
    from . import names
except ImportError:
    import names

CHUNK = 4000
MAX_FILE = 2_000_000
TEXT_EXT = {".md", ".txt", ".json", ".markdown"}
LIBRARY_DIRS = ("memory", "projects", "conversations", "live", "archive")     # settings: recall.library_dirs
# Skill folders that are owner-only unless a skill inside says "shared: true". The owner's imported Claude projects
# hold finance, HR and personal material, and none of them was written with other readers in mind.
PRIVATE_SKILL_DIRS = ("claude-projects",)
RANK = {"job": 0, "note": 1, "skill": 2, "memory": 3, "projects": 4, "conversations": 5, "live": 6,
        "archive": 7, "chat": 8}
STOP = set("""a an and are as at be but by did do does for from had has have how i if in into is it its me my of on
or our so than that the their them then there these this to was we were what when where which who why will with
you your please can could would should about any know remember find""".split())   # plus the assistant's names
_LOCK = threading.Lock()


@dataclass
class Sources:
    library: Optional[Path] = None
    library_dirs: tuple = LIBRARY_DIRS
    skills: list = field(default_factory=list)
    private_skill_dirs: tuple = PRIVATE_SKILL_DIRS
    notes: list = field(default_factory=list)
    jobs: Optional[Path] = None

    @classmethod
    def from_settings(cls, roots, raw: dict) -> "Sources":
        r = raw.get("recall", {}) if isinstance(raw, dict) else {}
        ex = lambda p: Path(os.path.expanduser(p))  # noqa: E731
        if str((raw or {}).get("role", "owner")).lower() == "agent":
            # Another of the owner's agents (an inbox or marketing agent): its own skills and notes only, never the
            # owner's library or the Teams watcher's jobs, whatever else the settings say.
            return cls(library=None, skills=[roots.hermes / "skills"], notes=[roots.hermes / "standing-instructions.md"],
                       jobs=None)
        return cls(library=ex(r["library"]) if r.get("library") else roots.home / "ClaudeLibrary",
                   library_dirs=tuple(r.get("library_dirs") or LIBRARY_DIRS),
                   skills=[ex(p) for p in r["skills"]] if r.get("skills") else [roots.hermes / "skills"],
                   private_skill_dirs=tuple(r["private_skill_dirs"]) if isinstance(r.get("private_skill_dirs"), list)
                   else PRIVATE_SKILL_DIRS,
                   notes=[ex(p) for p in r["notes"]] if r.get("notes") else [roots.hermes / "standing-instructions.md"],
                   jobs=ex(r["jobs"]) if r.get("jobs") else roots.watcher / "state.json")


# ---------------------------------------------------------------------------------------------- reading
def _text(path: Path) -> str:
    raw = path.read_text(errors="replace")
    if path.suffix == ".json":
        try:
            vals = []

            def walk(v):
                if isinstance(v, str):
                    if len(v) > 2:
                        vals.append(v)
                elif isinstance(v, dict):
                    for k, x in v.items():
                        walk(x)
                elif isinstance(v, list):
                    for x in v:
                        walk(x)
            walk(json.loads(raw))
            return "\n".join(vals)
        except ValueError:
            return raw
    return raw


def _title(path: Path, text: str) -> str:
    m = re.search(r"(?m)^#\s+(.{3,120})$", text[:3000])
    return (m.group(1).strip() if m else path.stem.replace("-", " ").replace("_", " "))[:160]


def chunks(text: str, size: int = CHUNK) -> list[str]:
    out, cur = [], ""
    for para in re.split(r"\n\s*\n", text):
        while len(para) > size:
            if cur:
                out.append(cur); cur = ""
            out.append(para[:size]); para = para[size:]
        if len(cur) + len(para) + 2 > size and cur:
            out.append(cur); cur = ""
        cur = (cur + "\n\n" + para) if cur else para
    if cur.strip():
        out.append(cur)
    return out


def skill_private(skill_md: Path, private_dirs: tuple = ()) -> bool:
    """Is this skill owner-only?  A skill that says so always is ("private: true", "visibility: private" or
    "visibility: owner", or the owner's name as configured). A skill inside one of *private_dirs* (by default the
    owner's imported Claude projects: finance, HR, personal) is owner-only unless it says it is shared. A skill in
    such a folder that can't be read is treated as owner-only."""
    walled = any(part in private_dirs for part in skill_md.parent.parts)
    try:
        head = skill_md.read_text(errors="replace")[:1500]
    except OSError:
        return walled
    fm = head.split("---", 2)[1] if head.startswith("---") else ""
    who = "|" + re.escape(names.N.owner_slug) if names.N.owner_slug else ""
    if (re.search(r"(?im)^\s*(private|visibility)\s*:\s*(true|yes|private|owner" + who + r")\b", fm)
            or re.search(r"(?im)^\s*tags\s*:.*\bprivate\b", fm)):
        return True
    if walled:
        return not (re.search(r"(?im)^\s*(shared\s*:\s*(true|yes)|visibility\s*:\s*(shared|everyone))\b", fm)
                    or re.search(r"(?im)^\s*tags\s*:.*\bshared\b", fm))
    return False


def _files(root: Path) -> Iterable[Path]:
    if not root.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
        for f in filenames:
            p = Path(dirpath) / f
            if p.suffix.lower() in TEXT_EXT and not f.startswith("."):
                yield p


def documents(src: Sources) -> Iterable[dict]:
    """Every document: {path, src, title, mtime, private, chat, text}."""
    if src.jobs and src.jobs.is_file():
        try:
            todo = json.loads(src.jobs.read_text()).get("todo", {}) or {}
        except (OSError, ValueError):
            todo = {}
        for chat, jobs in todo.items():
            for j in jobs or []:
                if isinstance(j, dict) and j.get("text"):
                    yield {"path": f"job:{chat}:{j.get('n')}", "src": "job", "title": f"open job #{j.get('n')}",
                           "mtime": float(j.get("at") or 0), "private": 0, "chat": chat, "text": str(j["text"])}
    for note in src.notes:
        if note.is_file():
            yield from note_entries(note)
    for root in src.skills:
        private_dirs = {}
        for p in _files(root):
            skill_dir = next((a for a in [p.parent, *p.parents] if (a / "SKILL.md").is_file()), None)
            if skill_dir is None or root not in skill_dir.parents and skill_dir != root:
                continue
            if skill_dir not in private_dirs:
                private_dirs[skill_dir] = skill_private(skill_dir / "SKILL.md", src.private_skill_dirs)
            try:
                if p.stat().st_size > MAX_FILE:
                    continue
                text = _text(p)
            except OSError:
                continue
            rel = p.relative_to(skill_dir)
            title = f"skill {skill_dir.name}" + ("" if p.name == "SKILL.md" else f": {_title(p, text)} ({rel})")
            yield {"path": str(p), "src": "skill", "title": title, "mtime": p.stat().st_mtime,
                   "private": int(private_dirs[skill_dir]), "chat": None, "text": text}
    if src.library:
        for d in src.library_dirs:
            for p in _files(src.library / d):
                try:
                    st = p.stat()
                    if st.st_size > MAX_FILE:
                        continue
                    text = _text(p)
                except OSError:
                    continue
                yield {"path": str(p), "src": d, "title": _title(p, text), "mtime": st.st_mtime, "private": 1,
                       "chat": None, "text": text}


# Notes are one entry per tagged line: "[topic words] [scope] the fact (date)". The scope tag says who may see it:
# [shared] anyone the assistant talks to, [chat:<id>] that chat only, [private] or no tag the owner only. Lines that
# aren't an entry (headings, old free text) stay together as one owner-only document.
ENTRY = re.compile(r"^\[([^\]\n]{1,120})\]\s*(?:\[(private|shared|chat:[^\]\s]+)\]\s*)?(.+)$")


def note_entries(note: Path) -> Iterable[dict]:
    text = note.read_text(errors="replace")
    mtime = note.stat().st_mtime
    rest = []
    for n, line in enumerate(text.splitlines(), 1):
        m = ENTRY.match(line.strip())
        if not m:
            rest.append(line)
            continue
        topic, scope, body = m.group(1).strip(), (m.group(2) or "private"), m.group(3).strip()
        shared, chat = scope == "shared", scope[5:] if scope.startswith("chat:") else None
        yield {"path": f"{note}#{n}", "src": "note", "title": f"note: {topic}", "mtime": mtime,
               "private": 0 if (shared or chat) else 1, "chat": chat, "text": body}
    if any(l.strip() for l in rest):
        yield {"path": f"{note}#rest", "src": "note", "title": names.N.say("{Owners} notes"), "mtime": mtime, "private": 1,
               "chat": None, "text": "\n".join(rest)}


def topics(note: Path, limit: int = 1500) -> str:
    """The note topics, newest first, as one line of at most *limit* characters (the owner's private chat only)."""
    try:
        lines = note.read_text(errors="replace").splitlines()
    except OSError:
        return ""
    seen, out = set(), []
    for line in reversed(lines):
        m = ENTRY.match(line.strip())
        if not m or m.group(1).lower().startswith("teams-rule"):
            continue
        t = " ".join(m.group(1).split())
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    head = "Topics in your notes (recall finds the detail): "
    text, used = head, 0
    for t in out:
        add = ("; " if used else "") + t
        if len(text) + len(add) > limit:
            break
        text, used = text + add, used + 1
    return text if used else ""


# ---------------------------------------------------------------------------------------------- the index
SCHEMA = """
create table docs(id integer primary key, path text unique, src text, title text, mtime real, private integer, chat text);
create virtual table chunks using fts5(title, body, doc unindexed, tokenize='porter unicode61');
"""


def _insert(db, d) -> int:
    cur = db.execute("insert or replace into docs(path, src, title, mtime, private, chat) values (?,?,?,?,?,?)",
                     (d["path"], d["src"], d["title"], d["mtime"], d["private"], d["chat"]))
    doc = cur.lastrowid
    db.executemany("insert into chunks(title, body, doc) values (?,?,?)",
                   [(d["title"], c, doc) for c in chunks(d["text"])])
    return doc


def build(src: Sources, out: Path) -> dict:
    """Write a fresh index beside *out* and swap it in. Returns {docs, chunks, seconds, bytes}."""
    t0 = time.time()
    out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = out.with_name(out.name + f".building-{os.getpid()}")
    for p in (tmp, Path(str(tmp) + "-journal")):
        p.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.close(fd)
    db = sqlite3.connect(tmp)
    try:
        db.executescript("pragma journal_mode=off; pragma synchronous=off;" + SCHEMA)
        n = 0
        for d in documents(src):
            _insert(db, d)
            n += 1
        db.execute("insert into chunks(chunks) values ('optimize')")
        db.commit()
        nchunks = db.execute("select count(*) from chunks").fetchone()[0]
    finally:
        db.close()
    os.chmod(tmp, 0o600)
    with _LOCK:
        os.replace(tmp, out)
    return {"docs": n, "chunks": nchunks, "seconds": round(time.time() - t0, 2), "bytes": out.stat().st_size}


def reindex(src: Sources, out: Path, path: str) -> bool:
    """Bring one file up to date at once (the assistant just wrote a note or skill). The next full rebuild also does."""
    if not out.is_file():
        return False
    real = os.path.realpath(path)
    same = lambda p: os.path.realpath(p.split("#", 1)[0]) == real       # a notes file is many entries: path#line
    match = [d for d in documents(_narrow(src, Path(real))) if same(d["path"])]
    with _LOCK:
        db = sqlite3.connect(out, timeout=5)
        try:
            olds = [r[0] for r in db.execute("select id, path from docs where path in (?, ?) or path like ? or path like ?",
                                             (str(path), real, f"{path}#%", f"{real}#%")) if same(r[1])]
            for old in olds:
                db.execute("delete from chunks where doc = ?", (old,))
                db.execute("delete from docs where id = ?", (old,))
            for d in match:
                _insert(db, d)
            db.commit()
        finally:
            db.close()
    return bool(match)


def _narrow(src: Sources, path: Path) -> Sources:
    """The sources cut down to the one place *path* lives, so re-indexing a file reads only that file's tree."""
    for root in src.skills:
        if root in path.parents:
            skill = next((a for a in [path.parent, *path.parents] if (a / "SKILL.md").is_file()), root)
            return Sources(library=None, skills=[root] if skill == root else [skill.parent], notes=[], jobs=None)
    if any(path == n for n in src.notes):
        return Sources(library=None, skills=[], notes=[path], jobs=None)
    return Sources(library=None, skills=[], notes=[], jobs=None)


# ---------------------------------------------------------------------------------------------- search
def words(query: str) -> list[str]:
    out = []
    for w in re.findall(r"[\w$][\w$,.'’-]*", query.lower()):
        w = w.strip(",.'’-$")
        if len(w) >= 2 and w not in STOP and w not in names.N.assistant_words and w not in out:
            out.append(w)
    return out[:12]


def fts_queries(query: str) -> list[str]:
    """All words first; any word if that finds nothing. Every word is quoted, so punctuation is safe."""
    ws = words(query)
    if not ws:
        return []
    quoted = ['"' + w.replace('"', "") + '"' for w in ws]
    return [" ".join(quoted)] + ([" OR ".join(quoted)] if len(quoted) > 1 else [])


def search(index: Path, query: str, shared: bool, chat: Optional[str] = None, limit: int = 8,
           count_hidden: bool = False) -> dict:
    """{"hits": [...], "hidden": n}. In a shared chat the audience filter is part of the query, so rows only the
    owner may see are never read; with count_hidden (the owner's own turn in a shared chat) only their number is."""
    out = {"hits": [], "hidden": 0}
    if not index.is_file():
        return out
    vis = " and docs.private = 0 and (docs.chat is null or docs.chat = :chat)" if shared else ""
    db = sqlite3.connect(f"file:{index}?mode=ro", uri=True, timeout=5)
    try:
        best, used = {}, []
        for q in fts_queries(query):            # all words first; any word too when that finds under 3 files
            rows = db.execute(
                "select docs.path, docs.src, docs.title, docs.mtime, snippet(chunks, 1, '[', ']', ' … ', 24), "
                "bm25(chunks, 5.0, 1.0) from chunks join docs on docs.id = chunks.doc "
                f"where chunks match :q{vis} order by bm25(chunks, 5.0, 1.0) limit 200",
                {"q": q, "chat": chat}).fetchall()
            tier = len(used)
            for path, src, title, mtime, snip, score in rows:
                if path not in best:
                    best[path] = {"path": path, "src": src, "title": title, "mtime": mtime, "snippet": snip,
                                  "score": score, "tier": tier}
            if rows:
                used.append(q)
            if len(best) >= 3:
                break
        hits = sorted(best.values(), key=lambda h: (h["tier"], round(h["score"], 1), RANK.get(h["src"], 9), -h["mtime"]))
        out["hits"] = hits[:limit]
        out["query"] = " | ".join(used)
        if shared and count_hidden:
            for q in fts_queries(query):
                n = db.execute("select count(distinct chunks.doc) from chunks join docs on docs.id = chunks.doc "
                               "where chunks match :q and not (docs.private = 0 and (docs.chat is null or docs.chat = :chat))",
                               {"q": q, "chat": chat}).fetchone()[0]
                if n:
                    out["hidden"] = n
                    break
    except sqlite3.Error as e:
        out["error"] = str(e)
    finally:
        db.close()
    return out
