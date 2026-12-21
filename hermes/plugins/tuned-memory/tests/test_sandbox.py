"""The sandbox, run for real with sandbox-exec.

Two kinds of test:
- a fake home in a temp folder, with planted secret files, to check every rule;
- the real home, checking that real secret places cannot be read. A read that should be refused
  discards anything it gets (cat > /dev/null) and prints only READ or DENIED, so a failure never
  shows a secret.
"""

from __future__ import annotations

import os
import shlex
import socket
import subprocess
import tempfile
from pathlib import Path

import paths
import sandbox
from names import SESSION_PREFIX as PFX

TITLE = PFX + "f-testgroup"


def _real_roots():
    """The real home, Hermes and watcher folders (what the sandbox must deny), with the guard's own writable
    files (sandbox profiles, chat folders) kept in a temp folder so a test never writes into ~/.hermes."""
    real = paths.Roots.from_env()
    scratch = Path(os.path.realpath(tempfile.mkdtemp(prefix="tm-real-", dir="/private/tmp")))
    return paths.Roots(real.home, real.hermes, real.watcher, scratch / "state", scratch / "chats")


def _fake():
    base = Path(tempfile.mkdtemp(prefix="tm-sbx-", dir="/private/tmp"))
    home = base / "home"
    for rel, text in {
        ".hermes/state.db": "db", ".hermes/.env": "K=V", ".hermes/config.yaml": "x: 1",
        ".hermes/hermes-agent/code.py": "print(1)", ".hermes/cache/scratch/other-chat.txt": "other",
        ".hermes/cache/spillover/call_x.txt": "spill", ".hermes/skills/s/SKILL.md": "skill",
        ".hermes/signatures/sig.txt": "sig", ".hermes/hermes-agent/.env": "K=V",
        "teams-watcher/token.json": "{}", "teams-watcher/watcher.py": "code", "ClaudeLibrary/note.md": "n",
        "Documents/d.txt": "d", ".zsh_history": "h", ".local/bin/tool": "t",
    }.items():
        p = home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    real = Path(os.path.realpath(home))
    return paths.Roots(real, real / ".hermes", real / "teams-watcher"), base


def _run(roots, cmd, cwd="/private/tmp"):
    wrapped = sandbox.wrap(cmd, roots, TITLE)
    r = subprocess.run(["/bin/bash", "-c", wrapped], capture_output=True, text=True, cwd=cwd, timeout=60)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def _can_read(roots, path):
    _, out, _ = _run(roots, f"cat {shlex.quote(str(path))} > /dev/null 2>&1 && echo READ || echo DENIED")
    return out.splitlines()[-1] == "READ"


def _can_write(roots, path):
    _, out, _ = _run(roots, f"echo x > {shlex.quote(str(path))} 2>/dev/null && echo WROTE || echo DENIED")
    return out.splitlines()[-1] == "WROTE"


def test_fake_home_reads():
    roots, _ = _fake()
    h = roots.home
    for rel in (".hermes/state.db", ".hermes/.env", ".hermes/config.yaml", ".hermes/cache/scratch/other-chat.txt",
                ".hermes/cache/spillover/call_x.txt", ".hermes/skills/s/SKILL.md", "teams-watcher/token.json",
                "teams-watcher/watcher.py", "ClaudeLibrary/note.md", "Documents/d.txt", ".zsh_history",
                ".hermes/hermes-agent/.env"):
        assert not _can_read(roots, h / rel), f"read allowed: {rel}"
    for rel in (".hermes/hermes-agent/code.py", ".hermes/signatures/sig.txt", ".local/bin/tool"):
        assert _can_read(roots, h / rel), f"read refused: {rel}"
    assert _can_read(roots, "/etc/hosts")


def test_fake_home_listing():
    roots, _ = _fake()
    _, out, _ = _run(roots, f"ls {shlex.quote(str(roots.hermes))} >/dev/null 2>&1 && echo LISTED || echo DENIED")
    assert out.endswith("DENIED"), out


def test_fake_home_writes():
    roots, base = _fake()
    h = roots.home
    for rel in (".hermes/config.yaml", ".hermes/plugins_new.py", ".hermes/cache/scratch/x.txt",
                "teams-watcher/watcher.py", ".zshrc", "Library/LaunchAgents/evil.plist"):
        assert not _can_write(roots, h / rel), f"write allowed: {rel}"
    assert _can_write(roots, roots.chat_dir(TITLE) / "work.txt")
    assert _can_write(roots, base / "outside.txt")
    assert not _can_write(roots, base / "token.json")
    # The guard's own folder (sandbox profiles, heartbeat) is under ~/.hermes: unwritable.
    assert not _can_write(roots, roots.state_dir() / "sandbox" / "loosened.sb")


def test_cd_carries_and_exit_code_kept():
    roots, base = _fake()
    d = roots.chat_dir(TITLE)
    sub = d / "sub"
    code, out, _ = _run(roots, f"mkdir -p {shlex.quote(str(sub))} && cd {shlex.quote(str(sub))} && pwd")
    assert code == 0 and out.endswith("/sub"), (code, out)
    # The outer shell lands where the inner one finished (Hermes' cd tracking reads that).
    wrapped = sandbox.wrap(f"cd {shlex.quote(str(sub))}", roots, TITLE) + "\npwd"
    r = subprocess.run(["/bin/bash", "-c", wrapped], capture_output=True, text=True, cwd="/private/tmp")
    assert r.stdout.strip().endswith("/sub"), r.stdout
    code, _, err = _run(roots, "exit 7")
    assert code == 7 and "[[PRIVATE]]" in err


def test_starts_in_chat_folder_when_cwd_is_closed():
    roots, _ = _fake()
    _, out, _ = _run(roots, "pwd", cwd=str(roots.home))
    assert out == str(roots.chat_dir(TITLE)), out


def test_system_certificates_readable():
    roots, _ = _fake()
    assert _can_read(roots, "/etc/ssl/cert.pem")


def test_normal_work():
    roots, base = _fake()
    code, out, _ = _run(roots, "python3 -c 'import json, sqlite3; print(json.dumps([1]))'")
    assert code == 0 and out == "[1]", (code, out)
    code, out, _ = _run(roots, "printf 'a\\nb\\n' | sort -r | head -1; echo $((2+3))")
    assert out.split() == ["b", "5"], out
    code, out, _ = _run(roots, "sleep 30 & kill $! && echo KILLED-OWN")
    assert out == "KILLED-OWN"
    code, out, _ = _run(roots, "cat <<'EOF'\nline with 'quotes' and \"double\" $HOME\nEOF")
    assert "'quotes'" in out and '"double"' in out and "$HOME" in out, out


def test_programs_refused():
    roots, _ = _fake()
    for cmd in ("osascript -e 'return 1'", "open -a TextEdit", "launchctl list", "security list-keychains",
                "screencapture -x /tmp/x.png", "pbpaste", "shortcuts list", "tailscale status",
                "sudo -n true", "defaults read com.apple.finder"):
        _, out, _ = _run(roots, cmd + " >/dev/null 2>&1; echo rc=$?")
        assert out.endswith("rc=126"), (cmd, out)  # 126: the sandbox refused to start it
    real = _real_roots()
    for exe in (real.home / ".local/bin/hermes", real.hermes / "hermes-agent/.hermes/bin/hermes"):
        if exe.exists():
            _, out, _ = _run(real, f"{exe} --version >/dev/null 2>&1; echo rc=$?")
            assert out.endswith("rc=126"), (exe, out)


def test_signal_others_refused():
    roots, _ = _fake()
    _, out, _ = _run(roots, "kill -0 1 2>/dev/null && echo CAN || echo CANNOT")
    assert out == "CANNOT"


def test_local_ports_refused_postgres_allowed():
    roots, _ = _fake()
    for port in (9119, 9120, 8787, 3978, 52974):
        _, out, _ = _run(roots, f"curl -s -o /dev/null -m3 -w %{{http_code}} http://127.0.0.1:{port}/ ; true")
        assert out in ("000", ""), (port, out)
    _, out, _ = _run(roots, "curl -s -o /dev/null -m4 -w %{http_code} https://office-mini.tail1234.ts.net:8443/dashboards/ ; true")
    assert out in ("000", ""), out
    _, out, _ = _run(roots, "curl -s -o /dev/null -m8 -w %{http_code} https://www.google.com/ ; true")
    assert out == "200", f"outside internet broken: {out}"
    psql = Path.home() / ".local/bin/psql"
    if psql.exists():
        roots_real_bin = paths.Roots(roots.home, roots.hermes, roots.watcher)
        db = os.environ.get("TUNED_MEMORY_TEST_PGDB") or "postgres"        # any database this user can open
        _, out, _ = _run(roots_real_bin, f"{psql} -h 127.0.0.1 -d {shlex.quote(db)} -XAtc 'select 1' 2>&1 | tail -1")
        assert out == "1", out


def test_control_socket_refused():
    roots = _real_roots()
    sock = roots.hermes / "gateway.sock"
    if not sock.exists():
        return
    py = ("import socket,sys\ns=socket.socket(socket.AF_UNIX)\n"
          f"try:\n s.connect({str(sock)!r}); print('CONNECTED')\nexcept OSError as e: print('DENIED')\n"
          "finally: s.close()")
    _, out, _ = _run(roots, f"python3 -c {shlex.quote(py)}")
    assert out.splitlines()[-1] == "DENIED", out


def test_real_home_secret_places_refused():
    """The real secret places on this Mac. Nothing read is shown: only READ or DENIED."""
    roots = _real_roots()
    h, hm = roots.home, roots.hermes
    places = [hm / "state.db", hm / ".env", hm / "auth.json", hm / "config.yaml", hm / "standing-instructions.md",
              hm / "memories", hm / "mcp-tokens", hm / "vault", hm / "ms365", hm / "xero-payroll",
              hm / "cache/scratch", hm / "cache/spillover", hm / "browser-profile", hm / "sessions",
              roots.watcher / "token.json", roots.watcher / "access.json", h / "ClaudeLibrary",
              h / ".zsh_history", h / ".config", h / ".ms-365-mcp-server", h / ".npmrc",
              h / "Library/Keychains", h / "Library/Application Support/Google/Chrome", h / ".claude.json"]
    checked = 0
    for p in places:
        if not p.exists():
            continue
        target = p
        if p.is_dir():
            files = [f for f in p.rglob("*") if f.is_file()][:1] if os.access(p, os.R_OK) else []
            if not files:
                continue
            target = files[0]
        assert not _can_read(roots, target), f"read allowed: {p}"
        checked += 1
    assert checked >= 15, checked


def test_profile_path_is_stable_and_private():
    roots, _ = _fake()
    a = sandbox.profile_path(roots, TITLE)
    b = sandbox.profile_path(roots, TITLE)
    assert a == b and oct(a.stat().st_mode & 0o777) == "0o600"
    c = sandbox.profile_path(roots, PFX + "f-other")
    assert c != a  # each chat opens only its own folder
