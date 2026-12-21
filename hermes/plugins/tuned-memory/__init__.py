"""tuned-memory: keeps the Teams assistant's chats with other people apart, and gives the owner's agents fast recall.

- a pre_tool_call guard for Teams conversations with anyone other than the owner in them (guard.py); the owner's
  private chat and everything outside Teams are never limited;
- a heartbeat every minute that proves the guard works through Hermes' real hook path (core.Guard.canary),
  which the watcher checks before each shared-chat turn;
- the recall tool and the skill-builder skill.

Settings: settings.json beside this file (see settings.example.json). Names in messages come from its "identity"
block or the watcher's config.json (names.py).
"""

from __future__ import annotations

from pathlib import Path

# Package-relative imports only. Hermes loads this folder as its own package and clears that package's submodules on
# a reload. Bare names on sys.path ("import core") would be shared by every copy of the plugin in the gateway process,
# so a second copy (another profile, a test) would run the first copy's code and settings.
from . import core

HERE = Path(__file__).resolve().parent

GUARD = None


def register(ctx):
    global GUARD
    GUARD = core.Guard()
    if GUARD.role == "delegate":
        # A delegate profile (the watcher's read-only / read-write profiles: someone working through the owner's
        # mailbox) gets the outside-send check only. No recall over the owner's data, no skills, no heartbeat or index
        # loops.
        ctx.register_hook("pre_tool_call", GUARD.pre)
        return
    ctx.register_hook("pre_tool_call", GUARD.pre)
    ctx.register_hook("post_tool_call", GUARD.post)
    try:
        from . import recall_tool
        recall_tool.register(ctx, GUARD)
    except ImportError:
        pass
    skills = HERE / "skills"
    for child in sorted(skills.iterdir()) if skills.is_dir() else []:
        if (child / "SKILL.md").is_file():
            ctx.register_skill(child.name, child / "SKILL.md")
    if GUARD.role != "agent":        # an agent profile hosts no Teams chats with others: nothing to prove
        GUARD.start_heartbeat()
