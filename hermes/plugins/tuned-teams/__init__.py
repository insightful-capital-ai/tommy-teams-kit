"""tuned-teams: cards in Microsoft Teams for choosing the model, thinking effort and reply speed.

How it works, using only documented Hermes plugin hooks:

1. `pre_gateway_dispatch` rewrites a few incoming chat messages before Hermes reads them:
   bare /model, /reasoning and /fast become this plugin's own commands on Teams, and short
   names such as "/model chatgpt" become the exact Hermes command.
2. The plugin's commands (/models, /effort, /speed) post an Adaptive Card through the Teams
   app object that Hermes hands to plugins when Teams connects.
3. A button on the card posts a normal Hermes command as the person who clicked. Hermes's
   own /model, /reasoning or /fast then does the work and writes the confirmation, so access
   rules and switching logic stay Hermes's.
4. When Teams connects, the plugin gives the Teams app a card sender if the installed Teams SDK
   has none. Hermes's own cards (approval prompts with Once / Always / Deny buttons, "are you
   sure" prompts) need it; without it they all failed and arrived as plain text.

Nothing under ~/.hermes/hermes-agent is changed. health.py is this plugin's self-test.
"""

from __future__ import annotations

import inspect
import json
import logging
import os
import time

from . import core

logger = logging.getLogger("tuned-teams")

DATA_DIR = core.HERMES_HOME / "plugin-data" / "tuned-teams"
RUNTIME_FILE = DATA_DIR / "runtime.json"

_teams = {"app": None}          # the Teams app object, set when Teams connects
_catalog_cache = {"stamp": None, "data": None}
_runtime = {}                   # what this process has done; mirrored to RUNTIME_FILE


def _note(**fields):
    """Record what happened in the gateway so health.py can read it from outside."""
    _runtime.update(fields)
    _runtime.update(pid=os.getpid(), updated_at=time.time())
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = RUNTIME_FILE.with_name(RUNTIME_FILE.name + ".tmp")
        tmp.write_text(json.dumps(_runtime, indent=1), encoding="utf-8")
        tmp.replace(RUNTIME_FILE)
    except OSError as exc:
        logger.debug("could not write %s: %s", RUNTIME_FILE, exc)


def _catalog():
    """The model list, re-read when the file changes. A broken edit keeps the last good list."""
    source = core.USER_CATALOG if core.USER_CATALOG.is_file() else core.DEFAULT_CATALOG
    try:
        stamp = (str(source), source.stat().st_mtime_ns)
    except OSError:
        stamp = (str(source), 0)
    if _catalog_cache["data"] is None or _catalog_cache["stamp"] != stamp:
        try:
            _catalog_cache.update(stamp=stamp, data=core.load_catalog(source))
        except core.CatalogError as exc:
            logger.warning("model list not loaded: %s", exc)
            if _catalog_cache["data"] is None:
                _catalog_cache.update(stamp=stamp, data=core.load_catalog(core.DEFAULT_CATALOG))
            else:
                _catalog_cache["stamp"] = stamp
    return _catalog_cache["data"]


def _default_entry(catalog):
    """The catalog entry that is Hermes's configured default model, or None."""
    try:
        from hermes_cli.config import load_config
        model_cfg = (load_config() or {}).get("model") or {}
        if not isinstance(model_cfg, dict):
            return None
        return core.find_default(catalog, str(model_cfg.get("default") or model_cfg.get("model") or ""),
                                 str(model_cfg.get("provider") or ""))
    except Exception as exc:  # the card is still useful without the "default" tag
        logger.debug("could not read the default model: %s", exc)
        return None


def _platform_name(source):
    platform = getattr(source, "platform", None)
    return str(getattr(platform, "value", platform) or "").lower()


# --------------------------------------------------------------------------- Teams


class CardSender:
    """Stand-in for App.activity_sender, which Teams SDK 2.1 removed.

    Hermes's Teams connector still calls app.activity_sender.send(activity, conversation_ref) to
    post a card into a chat it has already heard from: approval prompts, "are you sure" prompts
    and the like. With no such attribute every one of those cards failed and Hermes fell back to
    text. This forwards to App.send, which is what the SDK offers now.
    """

    def __init__(self, app):
        self._app = app
        try:
            self._takes_url = "service_url" in inspect.signature(app.send).parameters
        except (TypeError, ValueError):
            self._takes_url = False

    async def send(self, activity, conversation_ref):
        conversation = getattr(getattr(conversation_ref, "conversation", None), "id", None)
        if not conversation:
            raise ValueError("the conversation reference has no conversation id")
        url = getattr(conversation_ref, "service_url", None)
        if url and self._takes_url:
            return await self._app.send(conversation, activity, service_url=url)
        return await self._app.send(conversation, activity)


def ensure_card_sender(app):
    """Give the Teams app a card sender when the SDK has none. Returns "native", "shim" or "failed: ..."."""
    current = getattr(app, "activity_sender", None)
    if current is not None:
        return "shim" if isinstance(current, CardSender) else "native"
    try:
        app.activity_sender = CardSender(app)
    except Exception as exc:
        logger.warning("tuned-teams: could not add a card sender to the Teams app: %s", exc)
        return f"failed: {type(exc).__name__}: {exc}"
    return "shim"


def _wire_teams(app, adapter):
    """Called by Hermes each time Teams connects, with the Teams app object."""
    _teams["app"] = app
    sender = ensure_card_sender(app)
    _note(wired_at=time.time(), wired_pid=os.getpid(), app_type=type(app).__name__,
          app_can_send=callable(getattr(app, "send", None)), card_sender=sender)
    logger.info("tuned-teams: Teams connected, cards are available (Hermes's own cards: %s sender)", sender)


def teams_activity(card):
    """A Teams message carrying one Adaptive Card. Used here and by the self-test."""
    from microsoft_teams.api import Attachment, MessageActivityInput
    try:
        return MessageActivityInput(attachments=[
            Attachment(content_type="application/vnd.microsoft.card.adaptive", content=card)])
    except Exception:
        from microsoft_teams.cards import AdaptiveCard
        return MessageActivityInput().add_card(AdaptiveCard.model_validate(card))


async def _send_teams_card(chat_id, card):
    """Post a card to a Teams chat. Returns None when sent, else why it was not."""
    app = _teams["app"]
    if app is None:
        return "Teams has not connected to this plugin yet"
    try:
        await app.send(chat_id, teams_activity(card))
        return None
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


# --------------------------------------------------------------------------- hook and commands


def _pre_gateway_dispatch(event=None, **kwargs):
    """Rewrite short commands before Hermes reads the message. Never blocks a message."""
    try:
        text = getattr(event, "text", None)
        platform = _platform_name(getattr(event, "source", None))
        new_text = core.rewrite(text, _catalog(), platform)
    except Exception as exc:
        logger.warning("tuned-teams: rewrite skipped: %s", exc, exc_info=True)
        _note(last_error=f"rewrite: {type(exc).__name__}: {exc}", last_error_at=time.time())
        return None
    if not new_text or new_text == text:
        return None
    _note(last_rewrite_at=time.time(), rewrites=int(_runtime.get("rewrites", 0)) + 1)
    return {"action": "rewrite", "text": new_text}


async def _show(kind, source, platform):
    catalog = _catalog()
    platform = str(platform or _platform_name(source)).lower()
    default_entry = _default_entry(catalog) if kind == core.CMD_MODELS else None
    if kind == core.CMD_MODELS:
        card, text = core.model_card(catalog, default_entry), core.model_text(catalog, platform, default_entry)
    elif kind == core.CMD_EFFORT:
        card, text = core.effort_card(catalog), core.effort_text(catalog)
    else:
        card, text = core.speed_card(catalog), core.speed_text(catalog)
    _note(last_command=kind, last_command_at=time.time(), last_command_platform=platform)
    if platform == "teams" and platform in catalog["card_platforms"] and source is not None:
        problem = await _send_teams_card(str(source.chat_id), card)
        if problem is None:
            _note(last_card_at=time.time(), cards=int(_runtime.get("cards", 0)) + 1)
            return None  # the card is the reply
        logger.warning("tuned-teams: card not sent, replying in text instead: %s", problem)
        _note(last_error=f"card: {problem}", last_error_at=time.time())
    return text


async def _cmd_models(raw_args: str = "", *, source=None, platform: str = "", **kwargs):
    return await _show(core.CMD_MODELS, source, platform)


async def _cmd_effort(raw_args: str = "", *, source=None, platform: str = "", **kwargs):
    return await _show(core.CMD_EFFORT, source, platform)


async def _cmd_speed(raw_args: str = "", *, source=None, platform: str = "", **kwargs):
    return await _show(core.CMD_SPEED, source, platform)


def register(ctx):
    ctx.register_platform_handler("teams", _wire_teams)
    ctx.register_hook("pre_gateway_dispatch", _pre_gateway_dispatch)
    ctx.register_command(core.CMD_MODELS, _cmd_models,
                         description="Choose the model for this chat")
    ctx.register_command(core.CMD_EFFORT, _cmd_effort,
                         description="Choose how hard the model thinks in this chat")
    ctx.register_command(core.CMD_SPEED, _cmd_speed,
                         description="Choose normal or fast replies")
