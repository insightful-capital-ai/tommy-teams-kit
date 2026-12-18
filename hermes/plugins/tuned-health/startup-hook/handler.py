"""Start the tuned-health check in the background when the gateway starts.

This is a Hermes gateway hook (~/.hermes/hooks/tuned-health/), not part of the plugin loader,
so the check still runs when an update has broken plugin loading. It only starts the runner
and returns; the runner does the work in its own process.
"""

import subprocess
import sys
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent.parent  # ~/.hermes
RUNNER = HOME / "plugins" / "tuned-health" / "runner.py"
LOG = HOME / "plugin-data" / "tuned-health" / "runner.log"


def handle(event_type, context):
    if not RUNNER.is_file():
        return
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "ab") as log:
        # --delay gives Teams and the other platforms time to connect before they are checked.
        subprocess.Popen([sys.executable, "-I", str(RUNNER), "--mode", "auto", "--delay", "75",
                          "--trigger", "gateway-start"],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
