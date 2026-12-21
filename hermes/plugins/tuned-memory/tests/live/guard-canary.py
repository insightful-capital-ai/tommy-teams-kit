import sys, json
from hermes_cli import plugins as pl
m = pl.get_plugin_manager(); m.discover_and_load(force=True)
mod = next(v for k, v in sys.modules.items() if k.endswith("core") and hasattr(v, "Guard") and hasattr(v, "CANARY_SESSION"))
g = mod.Guard()
print("CANARY", json.dumps(g.canary()))
print("BEAT", json.dumps({k: v for k, v in g.heartbeat().items() if k in ("ok", "checks", "plugin")}))
import threading; print("THREADS", [t.name for t in threading.enumerate() if "tuned-memory" in t.name])
