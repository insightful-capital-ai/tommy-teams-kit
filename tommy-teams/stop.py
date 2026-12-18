"""Ask the Hermes gateway to interrupt one named chat session. Prints JSON. Run with Hermes' Python.
Usage: stop.py <session title> [profile]. Closing the client alone does not stop a task: the work
runs inside the gateway, so it has to be told."""
import asyncio, json, os, sys
home = os.path.expanduser("~/.hermes")
os.environ["HERMES_HOME"] = os.path.join(home, "profiles", sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else home
sys.path.insert(0, os.path.join(home, "hermes-agent"))
if len(sys.argv) <= 2 or not sys.argv[2]:
    sys._hermes_pin_default_home = True
import hermes_bootstrap  # noqa: F401,E402  (sets up Hermes' packages)
from hermes_cli.gateway_client import GatewayClientError, connect_gateway  # noqa: E402


async def main(title):
    async with connect_gateway() as client:
        try:
            snap = await client.rpc("session.resume", session_id=title)
        except GatewayClientError:
            snap = await client.rpc("session.resume", title=title)
        res = await client.rpc("session.interrupt", session_id=snap["stored_session_id"],
                               execution_generation=snap.get("execution_generation", 0))
        return {"ok": True, "session": snap["stored_session_id"][:14], "result": res}

try:
    print("TOMMY_STOP " + json.dumps(asyncio.run(main(sys.argv[1])), default=str)[:600])
except Exception as exc:  # noqa: BLE001
    print("TOMMY_STOP " + json.dumps({"ok": False, "error": str(exc)[:300]}))
