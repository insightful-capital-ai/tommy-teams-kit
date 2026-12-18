"""Self-test for tuned-teams. Run by tuned-health; prints one JSON report.

Run it by hand with:  hermes tuned-health run --unit tuned-teams
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, os.environ.get("TUNED_HEALTH_LIB") or str(HERE.parent / "tuned-health"))
sys.path.insert(0, str(HERE))

from checklib import (HERMES_HOME, HERMES_SOURCE, Report, Skip, Warn, gateway_command,  # noqa: E402
                      gateway_pid, gateway_state, read_json, run_hermes)
import core  # noqa: E402

RUNTIME_FILE = HERMES_HOME / "plugin-data" / "tuned-teams" / "runtime.json"
FILES = ["__init__.py", "core.py", "plugin.yaml", "catalog.default.json", "health.py"]

report = Report("tuned-teams", "Teams cards for /model, /reasoning and /fast", connector="teams",
                files=[HERE / name for name in FILES])


@report.check("files", "The plugin's files and model list are in place",
              fix="Restore the missing file, or fix the JSON in the model list it names.")
def _files():
    missing = [name for name in FILES if not (HERE / name).is_file()]
    assert not missing, f"missing: {', '.join(missing)}"
    catalog = core.load_catalog()
    which = "your copy" if core.USER_CATALOG.is_file() else "the default list"
    return f"{len(catalog['models'])} models from {which}"


@report.check("logic", "Short commands and cards come out as designed",
              fix="core.py: rewrite() and the *_card() builders. This check has no Hermes dependency.")
def _logic():
    catalog = core.load_catalog(core.DEFAULT_CATALOG)
    first = catalog["models"][0]
    cases = [
        ("/model", "teams", "/models"), ("/model", "telegram", None),
        ("/reasoning", "teams", "/effort"), ("/reasoning status", "teams", "/reasoning"),
        ("/fast", "teams", "/speed"), ("/fast", "slack", None),
        (f"/model {first['key']}", "teams", core.switch_command(first)),
        (f"/model {first['key']} --global", "slack", core.switch_command(first) + " --global"),
        (f"/{first['key']}", "teams", core.switch_command(first)),
        (core.switch_command(first), "teams", None), ("/model reset", "teams", None),
        ("/reasoning high", "teams", None), ("hello /model", "teams", None), ("", "teams", None),
    ]
    for text, platform, expected in cases:
        got = core.rewrite(text, catalog, platform)
        assert got == expected, f"rewrite({text!r}, {platform}) gave {got!r}, expected {expected!r}"
    for name, card in (("model", core.model_card(catalog, first)), ("effort", core.effort_card(catalog)),
                       ("speed", core.speed_card(catalog))):
        buttons = core.card_buttons(card)
        assert card["type"] == "AdaptiveCard" and buttons, f"{name} card has no buttons"
        assert len(buttons) <= 6, f"{name} card has {len(buttons)} buttons; Teams shows 6"
        assert all(sent.startswith("/") for _, sent in buttons), f"{name} card button without a command"
        assert len(json.dumps(card)) < 20000, f"{name} card is too large for Teams"
    for _, sent in core.card_buttons(core.model_card(catalog)):
        # A button's command must reach Hermes unchanged, or become another real command.
        assert core.rewrite(sent, catalog, "teams") in (None,), f"button command {sent!r} would be rewritten"
    return f"{len(cases)} rewrites, 3 cards"


@report.check("hermes-hooks", "Hermes still offers the plugin hooks this uses",
              fix="Read the plugin guide in ~/.hermes/hermes-agent/website/docs/developer-guide/plugins/index.md "
                  "for the replacement of whatever is named here, then update __init__.py register().")
def _hooks():
    from hermes_cli.plugins import VALID_HOOKS
    from hermes_cli.plugins_context import PluginContext
    assert "pre_gateway_dispatch" in VALID_HOOKS, "the pre_gateway_dispatch hook is gone"
    for name in ("register_command", "register_hook", "register_platform_handler"):
        assert callable(getattr(PluginContext, name, None)), f"PluginContext.{name} is gone"
    params = inspect.signature(PluginContext.register_command).parameters
    assert "description" in params, "register_command no longer takes description="
    from hermes_cli.config import load_config
    assert callable(load_config)
    return "pre_gateway_dispatch, register_command, register_hook, register_platform_handler"


@report.check("teams-sdk", "The Teams SDK still accepts the cards",
              fix="__init__.py teams_activity(): check how microsoft_teams.api builds a message with an "
                  "Adaptive Card attachment in the installed SDK version.")
def _sdk():
    try:
        from microsoft_teams.apps import App
    except ImportError as exc:
        raise Skip(f"the Teams SDK is not installed here ({exc})")
    assert callable(getattr(App, "send", None)), "App.send is gone"
    sys.path.insert(0, str(HERE.parent))  # import the plugin as the package it is
    plugin = importlib.import_module(HERE.name)
    catalog = core.load_catalog()
    card = core.model_card(catalog)
    dumped = json.dumps(plugin.teams_activity(card).model_dump(by_alias=True, exclude_none=True))
    for needle in ("application/vnd.microsoft.card.adaptive", "messageBack", "displayText",
                   core.switch_command(catalog["models"][0])):
        assert needle in dumped, f"the built Teams message lost {needle!r}"
    return "a model card builds and keeps its button commands"


@report.check("card-sender", "Hermes's own Teams cards (approval buttons) can be sent",
              fix="Hermes's Teams connector posts its cards with app.activity_sender.send(activity, "
                  "conversation_ref) (_send_via_conv_ref in plugins/platforms/teams/adapter.py). Teams SDK "
                  "2.1 has no activity_sender, so __init__.py ensure_card_sender() adds one that forwards "
                  "to App.send. Compare those two with App.send in the installed microsoft_teams.apps and "
                  "make CardSender.send match them.")
def _card_sender():
    try:
        from microsoft_teams.apps import App
    except ImportError as exc:
        raise Skip(f"the Teams SDK is not installed here ({exc})")
    sys.path.insert(0, str(HERE.parent))
    plugin = importlib.import_module(HERE.name)

    class _Ref:  # what the connector keeps for a chat it has heard from
        service_url = "https://example.invalid/teams/"

        class conversation:
            id = "conv-1"

    class _App:  # an app with no sender of its own, like Teams SDK 2.1
        def __init__(self):
            self.calls = []

        async def send(self, conversation_id, activity, *, service_url=None):
            self.calls.append((conversation_id, activity, service_url))
            return "sent"

    class _Native:  # an SDK that has its own sender must be left alone
        activity_sender = object()

    app = _App()
    assert plugin.ensure_card_sender(app) == "shim", "the stand-in was not added to an app without a sender"
    assert plugin.ensure_card_sender(app) == "shim", "a second call did not recognise the stand-in"
    got = asyncio.run(app.activity_sender.send("CARD", _Ref))
    assert got == "sent" and app.calls == [("conv-1", "CARD", "https://example.invalid/teams/")], (
        f"the stand-in sent {app.calls!r}")
    assert plugin.ensure_card_sender(_Native()) == "native", "an SDK with its own sender was overridden"

    adapter = HERMES_SOURCE / "plugins" / "platforms" / "teams" / "adapter.py"
    wanted = adapter.is_file() and "activity_sender" in adapter.read_text(encoding="utf-8", errors="replace")
    if not wanted:
        return "Hermes's connector no longer calls activity_sender; the stand-in is unused"
    if hasattr(App, "activity_sender"):
        return "the Teams SDK has its own sender; the stand-in is unused"
    if "service_url" not in inspect.signature(App.send).parameters:
        raise Warn("App.send no longer takes service_url=, so cards go out on the app's default Teams address")
    return "the Teams SDK has no sender; the plugin's stand-in forwards cards to App.send"


def _card_failures_since(when):
    """The newest 'approval card failed to send' line Hermes logged after `when`, or None."""
    try:
        with open(HERMES_HOME / "logs" / "gateway.error.log", "rb") as handle:
            handle.seek(0, 2)
            handle.seek(max(0, handle.tell() - 300_000))
            lines = handle.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    newest = None
    for line in lines:
        if "send_exec_approval failed" not in line and "Button-based approval failed" not in line:
            continue
        stamp = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", line)
        if not stamp:
            continue
        try:
            at = time.mktime(time.strptime(stamp.group(1), "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            continue
        if at > when:
            newest = line[:220]
    return newest


@report.check("teams-connector-contract", "The Teams connector still hands plugins what this needs",
              fix="plugins/platforms/teams/adapter.py in the Hermes source: confirm it still calls "
                  "_wire_plugin_handlers with the Teams App, and still reads a message's text. If the "
                  "wording only moved, update the markers in this check.")
def _contract():
    adapter = HERMES_SOURCE / "plugins" / "platforms" / "teams" / "adapter.py"
    if not adapter.is_file():
        raise Warn(f"{adapter} was not found, so this could not be confirmed")
    text = adapter.read_text(encoding="utf-8", errors="replace")
    missing = [what for marker, what in (
        ("_wire_plugin_handlers(self._app)", "passing its App to plugin handlers"),
        ("activity.text", "reading the text of an incoming message"),
        ("on_message", "handling incoming messages"),
    ) if marker not in text]
    if missing:
        raise Warn("could not confirm the Teams connector is still " + " or ".join(missing))
    return "plugin handler wiring and message text handling are present"


@report.check("doctor", "Hermes's own plugin doctor accepts the plugin",
              fix="Run: hermes plugins doctor ~/.hermes/plugins/tuned-teams  and fix what it reports.")
def _doctor():
    code, out, err = run_hermes(["plugins", "doctor", str(HERE), "--ci"], timeout=120)
    tail = " | ".join((out + "\n" + err).strip().splitlines()[-4:])
    assert code == 0, f"plugin doctor failed: {tail}"
    return "passed"


@report.check("models-offered", "Every model on the list is still offered by its provider",
              fix="Edit the model list (catalog.default.json, or ~/.hermes/tuned-teams/catalog.json if it "
                  "exists) to a model the provider offers. `hermes model` lists them.")
def _models():
    cache = read_json(HERMES_HOME / "provider_models_cache.json", {}) or {}
    unknown, unchecked, stale = [], [], []
    for entry in core.load_catalog()["models"]:
        listed = cache.get(entry["provider"]) or {}
        offered = listed.get("models")
        name = f"{entry['model']} ({entry['provider']})"
        if not offered:
            unchecked.append(entry["provider"])
        elif entry["model"] not in offered:
            # Hermes only re-fetches a provider's list now and then. A model newer than the saved
            # list is missing from it while working fine, so an old list proves nothing.
            try:
                age_days = (time.time() - float(listed.get("at") or 0)) / 86400
            except (TypeError, ValueError):
                age_days = 9999
            if age_days > 1:
                stale.append(f"{name}, list saved {int(age_days)} days ago")
            else:
                unknown.append(name)
    assert not unknown, "no longer offered: " + ", ".join(unknown)
    if stale:
        raise Warn("not on Hermes's saved provider list, but that list is old, so this is unconfirmed: "
                   + "; ".join(stale) + ". Do not remove a model for this. Test it with: hermes chat -Q "
                   "--oneshot --provider <provider> -m <model> -q hi")
    if unchecked:
        raise Warn("no model list cached yet for: " + ", ".join(sorted(set(unchecked))))
    return "all offered"


@report.check("live-command", "The running gateway answers /models", live=True,
              fix="If this fails while 'doctor' passes, the plugin is not loaded in the gateway: check it is "
                  "under plugins.enabled in ~/.hermes/config.yaml, then `hermes gateway restart`. Look for "
                  "'tuned-teams' in ~/.hermes/logs/gateway.error.log.")
def _live_command():
    catalog = core.load_catalog()
    code, out, err = gateway_command("/models")
    assert code == 0, f"hermes chat exited {code}: {err or out}"[:400]
    missing = [e["label"] for e in catalog["models"] if e["label"] not in out]
    assert not missing, f"/models did not list {', '.join(missing)}. It said: {out[:300]}"
    runtime = read_json(RUNTIME_FILE, {}) or {}
    pid = gateway_pid()
    assert runtime.get("last_command") == "models" and runtime.get("pid") == pid, (
        f"/models answered, but not from the running gateway (gateway pid {pid}, "
        f"plugin last ran in pid {runtime.get('pid')})")
    return "answered from the running gateway"


@report.check("live-teams", "Teams handed its app to the plugin in this gateway run", live=True,
              fix="The plugin loaded but Teams did not connect to it. If the Teams connector check is also "
                  "failing, fix that first. Otherwise look for 'Wired native handlers from plugin "
                  "tuned-teams' in ~/.hermes/logs/gateway.log after a `hermes gateway restart`.")
def _live_teams():
    teams = (gateway_state().get("platforms") or {}).get("teams") or {}
    if teams.get("state") != "connected":
        raise Skip(f"Teams is not connected (state: {teams.get('state') or 'not configured'})")
    runtime = read_json(RUNTIME_FILE, {}) or {}
    pid = gateway_pid()
    assert runtime.get("wired_pid") == pid, (
        f"Teams is connected in gateway pid {pid}, but the plugin was last wired in pid "
        f"{runtime.get('wired_pid')}, so cards cannot be sent")
    assert runtime.get("app_can_send"), "the Teams app object has no send(), so cards cannot be sent"
    sender = runtime.get("card_sender")
    assert sender in ("native", "shim"), (
        f"Hermes's own cards (approval buttons) cannot be sent in this gateway run: card sender is {sender!r}")
    failed = _card_failures_since(runtime.get("wired_at", 0))
    assert not failed, f"an approval card failed to send since Teams connected: {failed}"
    last_error = runtime.get("last_error")
    if last_error and runtime.get("last_error_at", 0) > max(runtime.get("last_card_at", 0), runtime.get("wired_at", 0)):
        raise Warn(f"wired, but the last card or rewrite failed: {last_error}")
    return f"wired, {int(runtime.get('cards', 0))} cards sent since the gateway started, approval cards use the {sender} sender"


report.finish()
