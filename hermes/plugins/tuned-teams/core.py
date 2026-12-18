"""Pure logic for tuned-teams: the model list, the message rewrites and the cards.

Nothing in this file imports Hermes or the Teams SDK, so it can be tested on its own
(see health.py) and it cannot be broken by a Hermes update.
"""

from __future__ import annotations

import json
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent
HERMES_HOME = PLUGIN_DIR.parent.parent  # ~/.hermes
USER_CATALOG = HERMES_HOME / "tuned-teams" / "catalog.json"
DEFAULT_CATALOG = PLUGIN_DIR / "catalog.default.json"

# Commands this plugin registers. Bare /model, /reasoning and /fast are sent here on Teams.
CMD_MODELS, CMD_EFFORT, CMD_SPEED = "models", "effort", "speed"

# Chat surfaces where the hook that expands "/model chatgpt" does not run (local sessions).
LOCAL_SURFACES = {"cli", "tui", "desktop", "local", "acp", ""}

CARD_SCHEMA = "http://adaptivecards.io/schemas/adaptive-card.json"
CARD_VERSION = "1.4"


class CatalogError(ValueError):
    pass


def load_catalog(path=None):
    """The model list: the user's copy when there is one, else the default shipped here."""
    source = Path(path) if path else (USER_CATALOG if USER_CATALOG.is_file() else DEFAULT_CATALOG)
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CatalogError(f"cannot read {source}: {exc}") from exc
    return validate_catalog(data, str(source))


def validate_catalog(data, where="catalog"):
    if not isinstance(data, dict) or not isinstance(data.get("models"), list) or not data["models"]:
        raise CatalogError(f"{where}: needs a non-empty \"models\" list")
    seen = set()
    for entry in data["models"]:
        for field in ("key", "label", "provider", "model"):
            if not isinstance(entry.get(field), str) or not entry[field].strip():
                raise CatalogError(f"{where}: every model needs \"{field}\"")
        names = [entry["key"]] + list(entry.get("aliases") or [])
        entry["aliases"] = sorted({str(n).strip().lower() for n in names if str(n).strip()})
        clash = seen.intersection(entry["aliases"])
        if clash:
            raise CatalogError(f"{where}: the name \"{sorted(clash)[0]}\" is used by two models")
        seen.update(entry["aliases"])
    for section in ("effort", "speed"):
        rows = data.get(section) or []
        if not all(isinstance(r, dict) and r.get("value") and r.get("label") for r in rows):
            raise CatalogError(f"{where}: every \"{section}\" row needs \"value\" and \"label\"")
        data[section] = rows
    data["card_platforms"] = [str(p).lower() for p in (data.get("card_platforms") or ["teams"])]
    data["shortcut_commands"] = bool(data.get("shortcut_commands", True))
    return data


def alias_map(catalog):
    return {alias: entry for entry in catalog["models"] for alias in entry["aliases"]}


def switch_command(entry):
    """The exact Hermes command that switches a chat to this model."""
    return f"/model {entry['model']} --provider {entry['provider']}"


def find_default(catalog, model, provider):
    """The catalog entry that matches Hermes's configured default, if any."""
    for entry in catalog["models"]:
        if entry["model"] == model and (not provider or entry["provider"] == provider):
            return entry
    return None


# --------------------------------------------------------------------------- rewrites


def rewrite(text, catalog, platform):
    """What an incoming chat message should become, or None to leave it alone.

    - bare /model, /reasoning, /fast  -> this plugin's card command (card platforms only)
    - /reasoning status               -> bare /reasoning, which is how Hermes shows the current
                                         setting (card platforms only, where bare means the card)
    - /model chatgpt [flags]          -> /model <exact id> --provider <provider> [flags]
    - /chatgpt, /claude               -> the same switch (when shortcut_commands is on)
    Anything else, including a full /model command, is never touched.
    """
    if not isinstance(text, str):
        return None
    stripped = text.strip()
    if not stripped.startswith("/") or "\n" in stripped:
        return None
    parts = stripped.split(None, 1)
    command = parts[0][1:].lower()
    args = parts[1].strip() if len(parts) > 1 else ""
    cards = str(platform or "").lower() in catalog["card_platforms"]
    aliases = alias_map(catalog)

    if command == "model":
        if not args:
            return f"/{CMD_MODELS}" if cards else None
        tokens = args.split()
        entry = aliases.get(tokens[0].lower())
        if entry is None or "--provider" in tokens[1:]:
            return None
        return " ".join([switch_command(entry)] + tokens[1:])
    if command == "reasoning" and args.lower() == "status":
        return "/reasoning" if cards else None
    if not args:
        if command == "reasoning":
            return f"/{CMD_EFFORT}" if cards else None
        if command == "fast":
            return f"/{CMD_SPEED}" if cards else None
        if catalog["shortcut_commands"]:
            for entry in catalog["models"]:
                if command == entry["key"].lower():
                    return switch_command(entry)
    return None


# --------------------------------------------------------------------------- cards


def _button(title, send_text, shown_text):
    """A button that posts `shown_text` in the chat as the person and sends `send_text` to Hermes.

    The click arrives as an ordinary message from that person, so Hermes applies its own
    access rules and its own /model, /reasoning or /fast does the work.
    """
    return {
        "type": "Action.Submit",
        "title": title,
        "data": {"msteams": {"type": "messageBack", "text": send_text, "displayText": shown_text}},
    }


def _card(title, intro, facts, actions, footer=""):
    body = [
        {"type": "TextBlock", "text": title, "weight": "Bolder", "size": "Medium", "wrap": True},
        {"type": "TextBlock", "text": intro, "wrap": True, "isSubtle": True, "spacing": "Small"},
    ]
    if facts:
        body.append({"type": "FactSet", "spacing": "Medium", "facts": facts})
    if footer:
        body.append({"type": "TextBlock", "text": footer, "wrap": True, "isSubtle": True,
                     "size": "Small", "spacing": "Medium"})
    return {"type": "AdaptiveCard", "$schema": CARD_SCHEMA, "version": CARD_VERSION,
            "body": body, "actions": actions}


def model_card(catalog, default_entry=None):
    facts, actions = [], []
    for entry in catalog["models"]:
        note = entry.get("maker") or entry["provider"]
        if default_entry is not None and entry is default_entry:
            note += " · the default"
        facts.append({"title": entry["label"], "value": note})
        actions.append(_button(entry["label"], switch_command(entry),
                               f"Switch this chat to {entry['label']}"))
    actions.append(_button("Back to default", "/model reset", "Put this chat back on the default model"))
    actions.append(_button("What am I on?", "/status", "Show what this chat is using now"))
    return _card(
        "Model for this chat",
        "Pick one. It changes this chat only and stays until you switch again.",
        facts, actions,
    )


def effort_card(catalog):
    actions = [_button(row["label"], f"/reasoning {row['value']}",
                       f"Set thinking effort to {row['label'].lower()}") for row in catalog["effort"]]
    actions.append(_button("Back to default", "/reasoning reset", "Put thinking effort back to the default"))
    actions.append(_button("Current setting", "/reasoning status", "Show the current thinking effort"))
    return _card(
        "Thinking effort",
        "Higher effort thinks longer before it answers. This changes this chat only.",
        [], actions,
    )


def speed_card(catalog):
    actions = [_button(row["label"], f"/fast {row['value']}",
                       f"Set reply speed to {row['label'].lower()}") for row in catalog["speed"]]
    actions.append(_button("Current setting", "/fast status", "Show the current reply speed"))
    return _card(
        "Reply speed",
        "Fast asks the model provider for priority handling. Only some models support it.",
        [], actions,
    )


# --------------------------------------------------------------------------- plain text


def _short_or_exact(entry, platform):
    """The shortest command that works where the person is typing."""
    if str(platform or "").lower() in LOCAL_SURFACES:
        return switch_command(entry)
    return f"/model {entry['key']}"


def model_text(catalog, platform="", default_entry=None):
    lines = ["**Model for this chat**", ""]
    for entry in catalog["models"]:
        tag = " (the default)" if default_entry is not None and entry is default_entry else ""
        lines.append(f"- {entry['label']}{tag}: `{_short_or_exact(entry, platform)}`")
    lines += ["", "Back to the default: `/model reset`", "What this chat is using now: `/status`"]
    return "\n".join(lines)


def effort_text(catalog):
    levels = ", ".join(f"`{row['value']}`" for row in catalog["effort"])
    return ("**Thinking effort**\n\n"
            f"Send `/reasoning <level>` with one of: {levels}.\n"
            "Back to the default: `/reasoning reset`")


def speed_text(catalog):
    levels = ", ".join(f"`{row['value']}`" for row in catalog["speed"])
    return f"**Reply speed**\n\nSend `/fast <mode>` with one of: {levels}."


def card_buttons(card):
    """(title, text sent to Hermes) for every button on a card. Used by the self-test."""
    return [(a["title"], a["data"]["msteams"]["text"]) for a in card.get("actions", [])]
