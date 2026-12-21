"""Build the assistant's three Hermes profiles from the owner's own Hermes connectors, and the catalog of tools
the owner can hand out. Run after the owner's connectors change (./setup.sh profiles does it), then restart the gateway.

  tommyguest  chat only, no tools (level 1)    tommyro  look-ups and drafts (level 2)    tommyrw  can also act (level 3)

The profiles must already exist (setup.sh creates them; the names come from config.json). Each of the last two
holds every connector, but a conversation only gets the ones the watcher names with -t, so a person reaches
exactly what the owner granted them. Sign-ins are shared with the owner's Hermes through one token folder
(never copied: two copies would break each other on refresh). Prints a summary, never a secret."""
import fnmatch, json, os, re, sys
HOME = os.path.expanduser("~/.hermes")
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("HERMES_HOME", HOME)
sys._hermes_pin_default_home = True
sys.path.append(HERE)                                          # -I leaves this folder off the path
import hermes_env  # noqa: E402

yaml = hermes_env.need("yaml")

OUT = os.environ.get("TOMMY_SYNC_OUT") or HOME                 # where the profiles are written (a test can point this elsewhere)

CFG = json.load(open(os.path.join(HERE, "config.json")))
OWNER = CFG.get("owner_upn") or "the owner"                     # the owner's address, shown beside a tool's name
_first = lambda upn: re.split(r"[._-]", (upn or "").split("@")[0])[0].capitalize()
WHO = CFG.get("owner_name") or _first(CFG.get("owner_upn")) or "the owner"
BOT = CFG.get("bot_name") or ((CFG.get("names") or ["assistant"])[0]).capitalize()
OWN = CFG.get("own_tools") or "ms365_tommy"                       # the connector for the assistant's own account
OWNER_MS = CFG.get("owner_ms365") or "ms365"                    # the owner's own Microsoft 365 connector, if any
PROFILES = {k: CFG.get(k + "_profile") or "tommy" + k for k in ("guest", "ro", "rw")}
# Optional wording and limits per connector, from connectors.json beside this file (see connectors.example.json):
#   names       key -> [what the assistant calls it to the owner, what it calls it to others, [words the owner might use]]
#   safe_write  key -> tools a level 3 person may use on top of look-ups (everyday record-keeping only)
#   extra_read  key -> look-ups the connector forgot to label as read-only
# A connector that is not listed still works: it goes by its own name and stays look-up only.
try:
    EXTRA = json.load(open(os.path.join(HERE, "connectors.json")))
except (OSError, ValueError):
    EXTRA = {}
NAMES = {k: (v[0], v[1].replace("{OWNER}", WHO), list(v[2])) for k, v in (EXTRA.get("names") or {}).items()}
NAMES.setdefault(OWNER_MS, ("your Microsoft 365", f"{WHO}'s Microsoft 365", ["microsoft 365", "m365", "office 365", "onedrive"]))
MS365_FAMILY = tuple([OWNER_MS] + list(EXTRA.get("ms365_family") or []))
ACCOUNT_TOOLS = ["login", "logout", "verify-login", "list-accounts", "select-account", "remove-account"]
SEND_AS = ["send-*", "*-send-*", "forward-*", "reply-mail-message", "reply-all-mail-message",
           "reply-shared-mailbox-mail", "reply-all-shared-mailbox-mail", "delete-*", "accept-calendar-event",
           "decline-calendar-event", "tentatively-accept-calendar-event", "cancel-calendar-event"]
# What a level 3 person may change in the owner's own Microsoft accounts: drafts, filing, tasks, notes, spreadsheets.
# Everything that speaks or shares as the owner (send, invite, share, rules, raw Graph calls) is left out.
MS_SAFE_WRITE = ["create-draft-email", "create-reply-draft", "create-reply-all-draft", "create-forward-draft",
                 "add-mail-attachment", "move-mail-message", "copy-mail-message", "update-mail-message",
                 "create-mail-folder", "create-mail-child-folder", "create-todo-*", "update-todo-*",
                 "create-planner-task", "update-planner-task", "update-planner-task-details", "create-planner-bucket",
                 "create-onenote-page", "create-onenote-section", "create-onenote-section-page",
                 "create-outlook-contact", "update-outlook-contact", "create-outlook-category",
                 "*-excel-*", "create-onedrive-folder", "move-rename-onedrive-item"]
# In the owner's other systems a level 3 person gets everyday record-keeping only, named tool by tool in
# connectors.json. Anything that messages people as the owner, moves or approves money, changes settings or deletes
# should be left out there, so it goes to the owner for a yes.
SAFE_WRITE = EXTRA.get("safe_write") or {}
EXTRA_READ = EXTRA.get("extra_read") or {}
READISH = re.compile(r"(^|[-_])(get|list|search|read|find|fetch|view|profile|describe|inspect)([-_]|$)")
MAIL_RO = ["list-shared-mailbox-messages", "list-shared-mailbox-folder-messages", "list-shared-mailbox-folders",
           "list-shared-mailbox-child-folders", "get-shared-mailbox-message", "get-shared-mailbox-message-mime",
           "list-shared-mailbox-attachments", "get-shared-mailbox-attachment-content", "create-shared-mailbox-draft",
           "create-shared-mailbox-reply-draft", "create-shared-mailbox-reply-all-draft", "create-shared-mailbox-forward-draft"]
MAIL_RW = MAIL_RO + ["move-shared-mailbox-message", "update-shared-mailbox-message", "create-shared-mailbox-folder",
                     "create-shared-mailbox-child-folder", "add-shared-mailbox-attachment"]
# A delegate acts for the owner in his own mailbox and calendar, on the owner's own sign-in: read, draft, file, tag, send,
# reply, forward, and book or change meetings. Deleting, cancelling, inbox rules and mailbox settings are left
# out on purpose, so those still come to the owner for a yes.
MAIL_ACT = ["list-mail-messages", "list-mail-folder-messages", "list-mail-folders", "list-mail-child-folders",
            "get-mail-message", "read-mail-text", "list-mail-attachments", "get-mail-attachment-content",
            "create-draft-email", "create-reply-draft", "create-reply-all-draft", "create-forward-draft",
            "add-mail-attachment", "send-draft-message", "send-mail", "reply-mail-message", "reply-all-mail-message",
            "forward-mail-message", "move-mail-message", "copy-mail-message", "update-mail-message",
            "create-mail-folder", "create-mail-child-folder", "list-outlook-categories", "create-outlook-category",
            "get-mail-tips", "list-relevant-people", "list-users", "get-current-user"]
CAL_ACT = ["list-calendars", "list-calendar-events", "get-calendar-event", "get-calendar-view",
           "list-calendar-event-instances", "list-specific-calendar-events", "get-specific-calendar-event",
           "get-specific-calendar-view", "find-meeting-times", "get-schedule", "create-calendar-event",
           "update-calendar-event", "create-specific-calendar-event", "update-specific-calendar-event",
           "list-outlook-categories", "create-outlook-category", "list-relevant-people", "list-users"]
NEVER_ACT = re.compile(r"delete|cancel|rule|settings|permission|account|login|logout|override")
CAL = ["list-shared-calendars", "list-shared-calendar-events", "get-shared-calendar-view", "get-shared-specific-calendar-view"]

main = yaml.safe_load(open(os.path.join(HOME, "config.yaml")))
cache = json.load(open(os.path.join(HOME, "cache", "mcp_schema_cache.json")))
servers = main.get("mcp_servers") or {}
if OWN not in servers:
    sys.exit(f"{OWN} is not in {HOME}/config.yaml. Connect the assistant's own account first (./setup.sh connect).")
for prof in PROFILES.values():
    if not os.path.isdir(os.path.join(OUT, "profiles", prof)):
        sys.exit(f"Hermes profile {prof} does not exist. Create it first: hermes profile create {prof} --no-skills --no-alias")
own = {k: v for k, v in servers[OWN].items() if k != "tools"}
own_ro = json.load(open(os.path.join(HERE, "templates", "own_ro_tools.json")))["tools"]

ro = {OWN: {**own, "tools": {"include": own_ro}},
      "ownermail": {**own, "tools": {"include": MAIL_RO}}, "ownercal": {**own, "tools": {"include": CAL}}}
# The assistant's own Teams chats stay out of level 2 and 3 conversations: they would show one chat's messages in another.
rw = {OWN: {**own, "tools": {"exclude": ["*shared*", "delete-*", "*chat*", "*channel*", "*team*"]}},
      "ownermail": {**own, "tools": {"include": MAIL_RW}}, "ownercal": {**own, "tools": {"include": CAL}}}
catalog = {
    "mailbox": {"owner": "your mailbox", "name": f"{WHO}'s mailbox ({OWNER}), through the shared mailbox tools", "server": "ownermail",
                "aliases": ["mailbox", "inbox", "email", "emails", "mail", "outlook", "work email", "work emails"],
                "ro": len(MAIL_RO), "rw": len(MAIL_RW), "limit": "nothing can be sent from it"},
    "calendar": {"owner": "your calendar", "name": f"{WHO}'s calendar ({OWNER}), through the shared calendar tools", "server": "ownercal",
                 "aliases": ["calendar", "diary", "schedule"], "ro": len(CAL), "rw": len(CAL), "limit": "view only"},
}
owner_ms = servers.get(OWNER_MS)
owner_has = {t["name"] for t in (cache.get(OWNER_MS) or {}).get("tools", []) if isinstance(t, dict) and t.get("name")}
if isinstance(owner_ms, dict) and owner_ms.get("enabled") is not False and owner_has:
    owner_base = {k: v for k, v in owner_ms.items() if k != "tools"}
    for key, server, wanted, what in (
            ("mailbox", "ownermail_act", MAIL_ACT, "read, draft, file, tag, send, reply and forward. No deleting, no inbox rules or settings"),
            ("calendar", "ownercal_act", CAL_ACT, "view, book and change entries. No deleting or cancelling")):
        inc = sorted(t for t in wanted if t in owner_has and not NEVER_ACT.search(t))
        ro[server] = {**owner_base, "tools": {"include": list(inc)}}
        rw[server] = {**owner_base, "tools": {"include": list(inc)}}
        catalog[key].update({"act": server, "act_n": len(inc), "act_name": f"{WHO}'s own {key} ({OWNER}), acting as {WHO}: {what}",
                             "act_can": what.split(". ")[0]})
skipped = []
for key, block in servers.items():
    if key == OWN or not isinstance(block, dict) or block.get("enabled") is False:
        continue
    tools = [t for t in (cache.get(key) or {}).get("tools", []) if isinstance(t, dict) and t.get("name")]
    if not tools:
        skipped.append(key)                               # not signed in or never connected: nothing to hand out
        mine, name, aliases = NAMES.get(key, (key, key, [key.replace("-", " "), key]))
        catalog[key] = {"owner": mine, "name": name, "server": key, "off": True, "ro": 0, "rw": 0, "limit": "",
                        "aliases": sorted(set(aliases + [key, key.replace("-", " ")]))}
        continue
    names = [t["name"] for t in tools]
    readonly = [t["name"] for t in tools if isinstance(t.get("annotations"), dict) and t["annotations"].get("readOnlyHint") is True]
    if not readonly:                                      # a server that labels nothing: go by the tool's name
        readonly = [n for n in names if READISH.search(n)]
    readonly = sorted(set(readonly) | {n for n in EXTRA_READ.get(key, []) if n in names})
    if key in MS365_FAMILY:
        readonly = [n for n in readonly if n not in ACCOUNT_TOOLS]
    base = {k: v for k, v in block.items() if k != "tools"}
    ro[key] = {**base, "tools": {"include": sorted(readonly)}}
    if key in MS365_FAMILY:
        acting = sorted(set(readonly) | {n for n in names if any(fnmatch.fnmatch(n, pat) for pat in MS_SAFE_WRITE)
                                         and not any(fnmatch.fnmatch(n, pat) for pat in ACCOUNT_TOOLS + SEND_AS)})
    else:
        acting = sorted(set(readonly) | {n for n in SAFE_WRITE.get(key, []) if n in names})
    rw[key] = {**base, "tools": {"include": acting}}
    mine, name, aliases = NAMES.get(key, (key, key, [key.replace("-", " "), key]))
    catalog[key] = {"owner": mine, "name": name, "server": key, "aliases": sorted(set(aliases + [key, key.replace("-", " ")])),
                    "ro": len(readonly), "rw": len(acting),
                    "limit": "nothing is sent, shared or deleted from it" if key in MS365_FAMILY else "",
                    "covers": {OWNER_MS: "mail, calendar, files and Teams", **(EXTRA.get("covers") or {})}.get(key, "")}

model = {k: v for k, v in (main.get("model") or {}).items() if k in ("default", "provider", "base_url", "api_mode")}
persona = open(os.path.join(HERE, "templates", "persona.md")).read()
for k, v in (("BOT_FULL", CFG.get("bot_full_name") or BOT), ("OWNER_FULL", CFG.get("owner_full_name") or WHO), ("BOT", BOT),
             ("OWNER", WHO), ("ORG", CFG.get("org_name") or "the company"), ("TONE", CFG.get("tone") or "a relaxed workplace tone")):
    persona = persona.replace("{" + k + "}", v)
for prof, built in ((PROFILES["guest"], None), (PROFILES["ro"], ro), (PROFILES["rw"], rw)):
    pdir = os.path.join(OUT, "profiles", prof)
    cfg = {"model": model, "_config_version": main.get("_config_version"), "plugins": {"enabled": [], "disabled": []},
           "platform_toolsets": {"cli": []}}                # no built-in tools: only the connectors named below
    if built is not None:
        cfg["mcp_servers"] = built
    path = os.path.join(pdir, "config.yaml")
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write("# Written by tools_sync.py. Do not edit by hand: rerun it, then restart the gateway.\n")
        yaml.safe_dump(cfg, f, sort_keys=False, default_flow_style=False, width=1000)
    os.chmod(path, 0o600)
    open(os.path.join(pdir, "SOUL.md"), "w").write(persona)
    if built is None:
        continue
    link = os.path.join(pdir, "mcp-tokens")
    if os.path.islink(link):
        os.unlink(link)
    elif os.path.isdir(link):
        os.rmdir(link)                                    # only ever an empty folder here
    os.symlink(os.path.join(HOME, "mcp-tokens"), link)

with open(os.path.join(HERE, "tools.json"), "w") as f:
    json.dump(catalog, f, indent=2)
print("TOMMY_TOOLS " + json.dumps({"tools": {k: [v["ro"], v["rw"]] for k, v in catalog.items()}, "skipped": skipped,
                                   "act": {k: v["act_n"] for k, v in catalog.items() if v.get("act")}}))
