"""A delegate's send outside the company waits for the owner; inside the company it goes as before."""

import json
import os
import tempfile
from pathlib import Path

import core
import guard
from names import SESSION_PREFIX as PFX

IN = "jamie@example.com"
OUT = "someone@gmail.com"
CFG = {"external_send": "ask", "company_domains": ["example.com"]}


def fwd(addr):     # the shape Hermes stored for Sam's real forwards (a delegate profile's state.db), addresses made up
    return {"calls": [{"name": "mcp__ownermail_act__forward_mail_message",
                       "arguments": {"messageId": "AAMk", "body": {"Comment": "Please look at this.",
                                     "ToRecipients": [{"emailAddress": {"address": addr, "name": "X"}}]}}}]}


def send(to, cc=()):
    return {"body": {"Message": {"subject": "Hi", "body": {"content": f"cc {OUT} in the body is not a recipient"},
                                 "toRecipients": [{"emailAddress": {"address": a}} for a in to],
                                 "ccRecipients": [{"emailAddress": {"address": a}} for a in cc]}}}


def test_inside_company_send_is_untouched():
    assert guard.delegate_check("tool_call", fwd(IN), CFG) is None
    assert guard.delegate_check("mcp__ownermail_act__send_mail", send([IN], [IN.replace("jamie", "riley")]), CFG) is None
    assert guard.delegate_check("mcp__ownermail_act__forward_mail_message",
                                {"messageId": "x", "body": {"ToRecipients": [{"emailAddress": {"address": IN.upper()}}]}}, CFG) is None


def test_outside_send_is_held_for_owner():
    for tool, args in (("tool_call", fwd(OUT)), ("mcp__ownermail_act__send_mail", send([IN], [OUT])),
                       ("mcp__ownermail_act__send_mail", send([OUT])),
                       ("mcp__ownermail_act__forward_mail_message", {"body": {"ToRecipients": [{"emailAddress": {"address": "x@example.com.evil.io"}}]}})):
        out = guard.delegate_check(tool, args, CFG)
        assert out and out["action"] == "block" and guard.NEEDS_MARK in out["message"], (tool, args)
    assert OUT in guard.delegate_check("tool_call", fwd(OUT), CFG)["message"]


def test_unseen_recipients_are_held():
    # A reply goes to whoever wrote; its recipients aren't in the call, so the owner is asked.
    out = guard.delegate_check("tool_call", {"calls": [{"name": "mcp__ownermail_act__reply_all_mail_message",
                                                        "arguments": {"messageId": "x", "body": {"Comment": "Thanks"}}}]}, CFG)
    assert out and "can't check" in out["message"]


def test_everything_else_is_untouched():
    for tool, args in (("mcp__ownermail_act__list_mail_messages", {"top": 10}),
                       ("mcp__ownermail_act__move_mail_message", {"messageId": "x", "destinationId": "y"}),
                       ("mcp__ownermail_act__update_mail_message", {"messageId": "x", "body": {"isRead": True}}),
                       ("mcp__ownermail_act__create_forward_draft", {"messageId": "x", "body": {"ToRecipients": [{"emailAddress": {"address": OUT}}]}}),
                       ("mcp__ownermail_act__create_draft_email", {"body": {"toRecipients": [{"emailAddress": {"address": OUT}}]}}),
                       ("tool_describe", {"names": ["mcp__ownermail_act__send_mail"]}),
                       ("terminal", {"command": f"echo {OUT}"})):
        assert guard.delegate_check(tool, args, CFG) is None, tool


def test_invites_outside_are_held_inside_are_not():
    ev = lambda a: {"body": {"subject": "Catch up", "attendees": [{"emailAddress": {"address": a}, "type": "required"}]}}
    assert guard.delegate_check("mcp__ownercal_act__create_calendar_event", ev(IN), CFG) is None
    assert guard.delegate_check("mcp__ownercal_act__create_calendar_event", ev(OUT), CFG)["action"] == "block"
    assert guard.delegate_check("mcp__ownercal_act__create_calendar_event", {"body": {"subject": "Focus"}}, CFG) is None


def test_no_company_domains_holds_every_send():
    # The kit names no company: until delegate.company_domains is set, every recipient counts as outside.
    assert guard.delegate_check("tool_call", fwd(IN), {"external_send": "ask"})["action"] == "block"


def test_allow_setting_lets_it_through():
    assert guard.delegate_check("tool_call", fwd(OUT), {**CFG, "external_send": "allow"}) is None
    assert guard.delegate_check("tool_call", fwd(OUT), {})["action"] == "block"          # default is ask


def _guard(settings):
    base = Path(os.path.realpath(tempfile.mkdtemp(prefix="tm-deleg-", dir="/private/tmp")))
    p = base / "settings.json"; p.write_text(json.dumps(settings))
    return core.Guard(settings_path=p)


def _scratch_roots():
    """Every root in a temp folder, so a guard built here never opens or writes the live Hermes or watcher files."""
    base = Path(os.path.realpath(tempfile.mkdtemp(prefix="tm-deleg-roots-", dir="/private/tmp")))
    return {"home": str(base), "hermes": str(base / "hermes"), "watcher": str(base / "watcher"),
            "state": str(base / "state"), "db": str(base / "state.db"), "gateway_pid": str(base / "gw.pid")}


def test_delegate_role_runs_only_the_send_check():
    g = _guard({"role": "delegate", "delegate": CFG, "roots": _scratch_roots()})
    ctx = {"session_id": PFX + "anything"}
    assert g.pre(tool_name="tool_call", args=fwd(OUT), **ctx)["action"] == "block"
    assert g.pre(tool_name="tool_call", args=fwd(IN), **ctx) is None
    assert g.pre(tool_name="terminal", args={"command": "cat ~/.ssh/id_rsa"}, **ctx) is None    # rest unchanged


def test_owner_role_ignores_the_delegate_check():
    g = _guard({"roots": _scratch_roots()})
    assert g.role == "owner"
    assert guard.HELD_SEND.split(":")[0] not in str(g.pre(tool_name="tool_call", args=fwd(OUT), session_id="cron-x") or "")
