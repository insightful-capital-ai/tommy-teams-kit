"""The names and service label the helper scripts use, read from config.json beside this file.
tommy.py keeps its own copy of this logic so it stays a single standard-library file."""
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
try:
    with open(os.path.join(HERE, "config.json")) as f:
        CONFIG = json.load(f)
except (OSError, ValueError):
    CONFIG = {}
_first = lambda upn: re.split(r"[._-]", (upn or "").split("@")[0])[0].capitalize()
_names = [n for n in (CONFIG.get("names") or []) if n] or ["assistant"]
BOT = CONFIG.get("bot_name") or _names[0].capitalize()
OWNER = CONFIG.get("owner_name") or _first(CONFIG.get("owner_upn")) or "the owner"
SERVICE = CONFIG.get("service_label") or "com.tommy-teams.watcher"
