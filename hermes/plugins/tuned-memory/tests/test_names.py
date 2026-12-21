"""Names in messages and the identifiers shared with the watcher come from settings or the kit's config, never code."""

import json
import os
import tempfile
from pathlib import Path

import audience
import guard
import memory_index as mi
import names
import paths
import recall


def _dir(config=None):
    d = Path(os.path.realpath(tempfile.mkdtemp(prefix="tm-names-", dir="/private/tmp")))
    if config is not None:
        (d / "config.json").write_text(json.dumps(config))
    return d


def test_neutral_wording_when_nothing_is_set():
    n = names.configure({}, _dir())
    assert (n.owner, n.assistant, n.admin) == ("the owner", "the assistant", "the admin")
    out = guard.off_limits(audience.Audience("t", {"private": False}), "the browser")
    assert "The owner can help with it." in out["message"]
    out = guard.off_limits(audience.Audience("t", {"private": False, "sender_is_owner": True}), "the browser")
    assert "The owner asked for it" in out["message"] and "the owner's private chat" in out["message"]
    assert n.owner_slug == ""


def test_names_from_the_watchers_config():
    n = names.configure({}, _dir({"owner_upn": "alex.carter@example.com", "bot_name": "Ava", "names": ["ava", "av"]}))
    assert n.owner == "Alex" and n.assistant == "Ava" and set(n.assistant_words) == {"ava", "av"}
    assert "only Alex can ask me" in guard.not_owner_write()
    assert recall.words("ava where is the lease") == ["lease"]       # the assistant's names are not search words


def test_settings_identity_wins_over_the_watcher():
    n = names.configure({"identity": {"owner": "Sam", "assistant": "Max", "admin": "Riley"}},
                        _dir({"owner_name": "Alex", "bot_name": "Ava"}))
    assert (n.owner, n.assistant, n.admin) == ("Sam", "Max", "Riley")
    assert guard.say(guard.HELD_SEND, what="email x").count("Sam's yes") == 1


def test_sender_field_and_session_prefix_are_settings():
    n = names.configure({"watcher": {"session_prefix": "assist-", "sender_field": "sender_is_boss"}}, None)
    assert audience.is_teams_title("assist-f-1234") and not audience.is_teams_title(names.SESSION_PREFIX + "f-1234")
    assert audience.Audience("t", {"private": True, "sender_is_boss": True}).owner_private
    assert not audience.Audience("t", {"private": True, "sender_is_owner": True}).owner_private
    names.configure({}, None)
    assert audience.is_teams_title(names.SESSION_PREFIX + "f-1234")
    assert audience.Audience("t", {"private": True, "sender_is_owner": True}).owner_private


def test_owner_only_folders_follow_the_owners_name():
    base = Path(os.path.realpath(tempfile.mkdtemp(prefix="tm-names-mi-", dir="/private/tmp")))
    home = base / "home"; hermes = home / ".hermes"
    for rel in ("skills/claude-projects/proj-plans-alex-only/SKILL.md", "skills/claude-projects/proj-open/SKILL.md"):
        p = hermes / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text("---\nname: x\nshared: true\n---\nx")
    roots = paths.Roots(home, hermes, home / "watcher", base / "state", base / "chats")
    names.configure({"identity": {"owner": "Alex"}}, None)
    idx = mi.build(roots)
    assert "proj-open" in idx and "proj-plans-alex-only" not in idx and "Alex's Claude projects" in idx
    names.configure({}, None)
    assert "proj-plans-alex-only" in mi.build(roots)          # with no owner named, only "owner-only" is a wall
