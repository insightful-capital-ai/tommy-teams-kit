"""Which places on this Mac a chat with other people may read or write.

The owner's private chat is never limited by anything here. These rules apply only to a Teams
conversation that has someone other than the owner in it (see audience.py).

The home folder is denied as a whole and a short list is opened back up. There are too many
secret stores in it (token caches, payroll folders, every chat's attachments, config backups,
Chrome's profile, shell history) to list them one by one and trust the list to stay complete
after the next install.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

try:
    from .names import WATCHER_FOLDER
except ImportError:
    from names import WATCHER_FOLDER


@dataclass(frozen=True)
class Roots:
    home: Path          # the Mac user's home
    hermes: Path        # the owner's default Hermes home (~/.hermes)
    watcher: Path       # the Teams watcher's folder (names.WATCHER_FOLDER under the home)
    state: Path = None  # the guard's own files (heartbeat, sandbox profiles, recall index)
    chats: Path = None  # per-chat working folders

    def __post_init__(self):
        if self.state is None:
            object.__setattr__(self, "state", self.hermes / "tuned-memory")
        if self.chats is None:
            object.__setattr__(self, "chats", self.hermes / "cache" / "chats")

    @classmethod
    def from_env(cls) -> "Roots":
        """Live defaults, each overridable (tests and throwaway profiles point them elsewhere)."""
        env = os.environ.get
        home = Path(env("TUNED_MEMORY_HOME") or Path.home())
        hermes = Path(env("TUNED_MEMORY_HERMES") or home / ".hermes")
        watcher = Path(env("TUNED_MEMORY_WATCHER") or home / WATCHER_FOLDER)
        state = env("TUNED_MEMORY_STATE")
        chats = env("TUNED_MEMORY_CHATS")
        return cls(_real(home), _real(hermes), _real(watcher),
                   _real(Path(state)) if state else None, _real(Path(chats)) if chats else None)

    @classmethod
    def from_settings(cls, settings: dict) -> "Roots":
        base = cls.from_env()
        pick = lambda key, cur: _real(Path(os.path.expanduser(settings[key]))) if settings.get(key) else cur  # noqa: E731
        hermes = pick("hermes", base.hermes)
        own = hermes != base.hermes       # another Hermes folder named: its state and chat folders go with it
        return cls(pick("home", base.home), hermes, pick("watcher", base.watcher),
                   pick("state", None if own else base.state), pick("chats", None if own else base.chats))

    def chat_dir(self, title: str) -> Path:
        """This conversation's own working folder: the only writable place under the home."""
        return self.chats / safe_name(title)

    def state_dir(self) -> Path:
        return self.state


def _real(p: Path) -> Path:
    try:
        return Path(os.path.realpath(p))
    except OSError:
        return p


def safe_name(title: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", title or "untitled")[:120] or "untitled"


# Opened back up for reading inside the denied home. Nothing here holds another chat's content
# or a secret: Hermes' code and bundled Python, the assistant's signature images, shared assets, the tools
# the terminal needs (psql lives in ~/.local), and package caches.
HERMES_READABLE = ("hermes-agent", "tools", "assets", "signatures", "dashboard-themes",
                   "cache/pnpm", "cache/model_catalog.json", "SOUL.md")
HOME_READABLE = (".local/bin", ".local/lib", ".local/share/postgresql", ".npm", ".cache/pip",
                 "Library/Python", "Applications")

# Never readable even inside an opened place (a file type that is a secret wherever it sits).
SECRET_NAME = re.compile(
    r"(^|/)(token\.json|auth\.json|\.env(\.[^/]*)?|\.envrc|credentials(\.json)?|\.netrc|"
    r"\.git-credentials|\.npmrc|id_(rsa|ed25519|ecdsa)[^/]*)$")


def readable(path: str | os.PathLike, roots: Roots, title: str) -> bool:
    """May a chat with others read *path*? Outside the home: yes. Inside: only the opened places."""
    p = _real(Path(os.path.expanduser(str(path))))
    s = str(p)
    if SECRET_NAME.search(s):
        return False
    if not _inside(p, roots.home) and not _inside(p, roots.hermes) and not _inside(p, roots.watcher):
        return True
    chat = roots.chat_dir(title)
    if _inside(p, chat):
        return True
    for rel in HERMES_READABLE:
        if _inside(p, roots.hermes / rel):
            return True
    for rel in HOME_READABLE:
        if _inside(p, roots.home / rel):
            return True
    return False


def writable(path: str | os.PathLike, roots: Roots, title: str) -> bool:
    """May a chat with others write *path*? Only its own folder inside the home; anywhere else
    that macOS lets this user write (scratch space in /tmp) is fine."""
    p = _real(Path(os.path.expanduser(str(path))))
    if SECRET_NAME.search(str(p)):
        return False
    if _inside(p, roots.chat_dir(title)):
        return True
    return not (_inside(p, roots.home) or _inside(p, roots.hermes) or _inside(p, roots.watcher))


def _inside(p: Path, root: Path) -> bool:
    try:
        p.relative_to(root)
        return True
    except ValueError:
        return False
