"""Estimate what a conversation's tokens cost, using Hermes' own price table. Prints JSON. Run with Hermes' Python.
Usage: cost.py '{"input": n, "output": n, "cache_read": n, "cache_write": n}'"""
import json, os, sys
sys.path.insert(0, os.path.expanduser("~/.hermes/hermes-agent"))
os.environ.setdefault("HERMES_HOME", os.path.expanduser("~/.hermes"))
sys._hermes_pin_default_home = True
sys.path.append(os.path.dirname(os.path.abspath(__file__)))    # -I leaves this folder off the path
import hermes_env  # noqa: E402
hermes_env.need("yaml")                                        # makes Hermes' own packages importable, on any Hermes version
from agent.usage_pricing import CanonicalUsage, estimate_usage_cost  # noqa: E402
from hermes_cli.config import read_raw_config  # noqa: E402

u = json.loads(sys.argv[1])
m = (read_raw_config() or {}).get("model") or {}
model = (m.get("default") or m.get("model")) if isinstance(m, dict) else str(m)
provider = m.get("provider") if isinstance(m, dict) else None
res = estimate_usage_cost(model, CanonicalUsage(input_tokens=int(u.get("input", 0)), output_tokens=int(u.get("output", 0)),
                                                cache_read_tokens=int(u.get("cache_read", 0)),
                                                cache_write_tokens=int(u.get("cache_write", 0))), provider=provider)
print("TOMMY_COST " + json.dumps({"label": res.label, "amount": str(res.amount_usd), "status": res.status, "model": model}))
