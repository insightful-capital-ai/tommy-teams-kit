"""Who the plugin's messages name, and the identifiers it shares with the Teams watcher.

No person is named in the code. The names come from, first match wins:
1. the "identity" block of this plugin's settings.json (owner, assistant, admin, assistant_words);
2. the Teams watcher's own config.json (owner_name, owner_upn, bot_name, names), the same file the kit's identity.py
   reads;
3. neutral wording: "the owner", "the assistant", "the admin".

The functional identifiers below must match what the kit's Teams watcher writes. Each one can be changed in
settings.json under "watcher" if a watcher is set up differently.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# The watcher's folder under the home, as the kit installs it.
WATCHER_FOLDER = "tommy-teams"
# The watcher's session_name(): every Hermes conversation it starts is titled "<prefix><mode>-<hash>". Only a
# conversation with this prefix is a Teams conversation; everything else is the owner's own and never limited.
SESSION_PREFIX = "tommy-"
# The audience record field the watcher sets when the owner sent the turn (its audience_record()). The generic
# watcher writes "sender_is_owner"; the setting is only for a watcher that names it differently.
SENDER_FIELD = "sender_is_owner"


@dataclass
class Names:
    owner: str = "the owner"
    assistant: str = "the assistant"
    admin: str = "the admin"
    assistant_words: tuple = ()          # what people call the assistant: left out of recall searches
    session_prefix: str = SESSION_PREFIX
    sender_field: str = SENDER_FIELD
    _named: bool = field(default=False, repr=False)

    @property
    def Owner(self) -> str:             # at the start of a sentence
        return _cap(self.owner)

    @property
    def owners(self) -> str:            # possessive: "Alex's", "the owner's"
        return self.owner + ("'" if self.owner.endswith("s") else "'s")

    @property
    def Owners(self) -> str:
        return _cap(self.owners)

    @property
    def Assistant(self) -> str:
        return _cap(self.assistant)

    @property
    def assistants(self) -> str:
        return self.assistant + ("'" if self.assistant.endswith("s") else "'s")

    @property
    def Admin(self) -> str:
        return _cap(self.admin)

    @property
    def owner_slug(self) -> str:
        """The owner's name as it appears in folder names ("alex"), or "" when no name is set."""
        return re.sub(r"[^a-z0-9]+", "-", self.owner.lower()).strip("-") if self._named else ""

    def fmt(self) -> dict:
        """The placeholders every message template may use."""
        return {"owner": self.owner, "Owner": self.Owner, "owners": self.owners, "Owners": self.Owners,
                "assistant": self.assistant, "Assistant": self.Assistant, "assistants": self.assistants,
                "admin": self.admin, "Admin": self.Admin}

    def say(self, template: str, **kw) -> str:
        return template.format(**{**self.fmt(), **kw})

    def is_teams_title(self, title: Optional[str]) -> bool:
        return bool(title) and str(title).startswith(self.session_prefix)

    def sender_is_owner(self, record: dict) -> bool:
        return bool((record or {}).get(self.sender_field))


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _first(upn: str) -> str:
    return re.split(r"[._-]", (upn or "").split("@")[0])[0].capitalize()


def load(raw: Optional[dict], watcher_dir: Optional[Path]) -> Names:
    """The names for one plugin copy, from its settings and the watcher's config.json."""
    raw = raw if isinstance(raw, dict) else {}
    ident = raw.get("identity") if isinstance(raw.get("identity"), dict) else {}
    wcfg = raw.get("watcher") if isinstance(raw.get("watcher"), dict) else {}
    kit = {}
    if watcher_dir is not None:
        try:
            kit = json.loads((Path(watcher_dir) / "config.json").read_text())
        except (OSError, ValueError):
            kit = {}
        kit = kit if isinstance(kit, dict) else {}
    kit_words = [str(w).lower() for w in (kit.get("names") or []) if w]
    owner = str(ident.get("owner") or kit.get("owner_name") or _first(kit.get("owner_upn")) or "").strip()
    assistant = str(ident.get("assistant") or kit.get("bot_name")
                    or (kit_words[0].capitalize() if kit_words else "")).strip()
    words = [str(w).lower() for w in (ident.get("assistant_words") or kit_words) if w]
    if assistant and assistant.lower() not in words:
        words.append(assistant.lower())
    return Names(owner=owner or "the owner", assistant=assistant or "the assistant",
                 admin=str(ident.get("admin") or "").strip() or "the admin",
                 assistant_words=tuple(words),
                 session_prefix=str(wcfg.get("session_prefix") or SESSION_PREFIX),
                 sender_field=str(wcfg.get("sender_field") or SENDER_FIELD),
                 _named=bool(owner))


# The names in use. core.Guard sets them from its settings when the plugin loads; tests set them directly.
N = Names()


def configure(raw: Optional[dict], watcher_dir: Optional[Path]) -> Names:
    global N
    N = load(raw, watcher_dir)
    return N
