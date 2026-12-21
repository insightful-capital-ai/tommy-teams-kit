"""macOS sandbox for terminal commands in a chat with other people.

The guard rewrites the terminal tool's ``command`` so the model's command runs inside
``sandbox-exec``. Hermes' own wrapper (environment snapshot, cd tracking) stays outside and keeps
working: the inner shell reports its last directory back so ``cd`` still carries to the next call.

What the profile refuses:
- reading or writing the home folder, except the places paths.py opens back up and this chat's
  own folder (read and write);
- secret-looking files anywhere (token.json, .env, keys);
- connections to this Mac (every local port but Postgres 5432), which covers the dashboard, the
  web app, the dashboards server, Chrome's debugging port and the Teams bot;
- Hermes' control sockets;
- AppleScript and Apple events to any app, and the tools that reach outside the sandbox:
  open, launchctl, security (keychain), screencapture, the clipboard, Shortcuts, Automator,
  tailscale, sudo and the hermes command itself;
- signalling processes the command did not start.
"""

from __future__ import annotations

import hashlib
import os
import shlex
from pathlib import Path

try:
    from . import names
    from .paths import HERMES_READABLE, HOME_READABLE, Roots
except ImportError:
    import names
    from paths import HERMES_READABLE, HOME_READABLE, Roots

SANDBOX_EXEC = "/usr/bin/sandbox-exec"

DENIED_PROGRAMS = (
    "/usr/bin/osascript", "/usr/bin/osacompile", "/usr/bin/open", "/bin/launchctl",
    "/usr/bin/security", "/usr/sbin/screencapture", "/usr/bin/pbpaste", "/usr/bin/pbcopy",
    "/usr/bin/shortcuts", "/usr/bin/automator", "/usr/bin/sudo", "/usr/local/bin/tailscale",
    "/usr/bin/tccutil", "/usr/bin/defaults", "/usr/sbin/systemsetup", "/usr/bin/dscl",
)
DENIED_PROGRAM_TREES = ("/Applications/Tailscale.app",)

# Services a command could use to reach outside the sandbox without exec'ing a program:
# the clipboard, the keychain daemon, the window server (screen capture) and Launch Services
# (opening apps and URLs).
DENIED_SERVICES = ("com.apple.pasteboard.1", "com.apple.SecurityServer",
                   "com.apple.windowserver.active", "com.apple.coreservices.launchservicesd")

HINT = ("[shared chat] Protected places and admin tools are switched off in a chat with other "
        "people. If {owner} asked for this, reply with only [[PRIVATE]] and it will run in {owners} "
        "private chat.")


def hint() -> str:
    return names.N.say(HINT)


def _q(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def profile_text(roots: Roots, title: str) -> str:
    chat = roots.chat_dir(title)
    hermes_bins = (str(roots.home / ".local/bin/hermes"),
                   str(roots.hermes / "hermes-agent/.hermes/bin/hermes"))
    lines = [
        "(version 1)",
        "(allow default)",
        # The home, Hermes' home and the watcher's folder: no reading, no writing.
        "(deny file-read* file-write* " + " ".join(
            f"(subpath {_q(p)})" for p in sorted({str(roots.home), str(roots.hermes), str(roots.watcher)})) + ")",
        # Listing the home folder itself and walking down to an opened place still works.
        "(allow file-read-metadata " + " ".join(
            f"(literal {_q(p)})" for p in (roots.home, roots.hermes, roots.hermes / "cache",
                                           roots.chats, roots.home / ".local",
                                           roots.home / "Library")) + ")",
        "(allow file-read* " + " ".join(
            [f"(subpath {_q(roots.hermes / r)})" for r in HERMES_READABLE]
            + [f"(subpath {_q(roots.home / r)})" for r in HOME_READABLE]) + ")",
        f"(allow file-read* file-write* (subpath {_q(chat)}))",
        # Secret-looking files stay closed even inside an opened place.
        r'(deny file-read* file-write* (regex #"/(token\.json|auth\.json|\.env(\.[^/]*)?|\.envrc|'
        r'credentials(\.json)?|\.netrc|\.git-credentials|\.npmrc|id_(rsa|ed25519|ecdsa)[^/]*)$"))',
        # This Mac's own ports (and its Tailscale address, which macOS treats as local): all but Postgres.
        '(deny network-outbound (remote ip "localhost:*"))',
        '(allow network-outbound (remote ip "localhost:5432"))',
        # Hermes' control sockets.
        f"(deny network-outbound (remote unix-socket (subpath {_q(roots.hermes)})))",
        r'(deny network-outbound (remote unix-socket (regex #"/hermes-gw-[^/]+/control\.sock$")))',
        "(deny appleevent-send)",
        "(deny process-exec " + " ".join(f"(literal {_q(p)})" for p in DENIED_PROGRAMS + hermes_bins)
        + " " + " ".join(f"(subpath {_q(p)})" for p in DENIED_PROGRAM_TREES) + ")",
        "(deny mach-lookup " + " ".join(f"(global-name {_q(s)})" for s in DENIED_SERVICES) + ")",
        "(deny signal (target others))",
    ]
    return "\n".join(lines) + "\n"


def profile_path(roots: Roots, title: str) -> Path:
    """Write (once) and return this chat's profile. It sits in the guard's own folder, which the
    profile itself makes unwritable, so a sandboxed command cannot loosen it."""
    text = profile_text(roots, title)
    digest = hashlib.sha256(text.encode()).hexdigest()[:16]
    path = roots.state_dir() / "sandbox" / f"{digest}.sb"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    return path


def ensure_chat_dir(roots: Roots, title: str) -> Path:
    d = roots.chat_dir(title)
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def wrap(command: str, roots: Roots, title: str) -> str:
    """The terminal command to run in place of *command*."""
    prof = profile_path(roots, title)
    ensure_chat_dir(roots, title)
    chat = shlex.quote(str(roots.chat_dir(title)))
    # Start in this chat's folder when the current one is a closed place (the home, ~/.hermes).
    inner = f'trap \'pwd > "$__TM_CWD"\' EXIT\n[ -r . ] || cd {chat}\n' + command
    return "\n".join([
        "__TM_CWD=$(/usr/bin/mktemp -t tm-cwd) || exit 1",
        f'/usr/bin/env -u BASH_ENV -u ENV __TM_CWD="$__TM_CWD" {SANDBOX_EXEC} -f {shlex.quote(str(prof))} '
        f"/bin/bash -c {shlex.quote(inner)}",
        "__tm_s=$?",
        '__tm_d=$(/bin/cat "$__TM_CWD" 2>/dev/null); /bin/rm -f "$__TM_CWD"',
        '[ -n "$__tm_d" ] && cd "$__tm_d" 2>/dev/null',
        f'[ "$__tm_s" -ne 0 ] && echo {shlex.quote(hint())} >&2',
        "(exit $__tm_s)",
    ])


def available() -> bool:
    return os.access(SANDBOX_EXEC, os.X_OK)
