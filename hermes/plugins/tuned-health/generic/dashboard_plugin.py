"""Generic self-test for a dashboard-only plugin that has no health.py of its own.

Usage: dashboard_plugin.py <plugin folder>. A plugin can replace this by shipping health.py.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, os.environ.get("TUNED_HEALTH_LIB") or str(Path(__file__).resolve().parent.parent))

from checklib import Report, Skip, read_json  # noqa: E402

PLUGIN = Path(sys.argv[1]).resolve()
DASH = PLUGIN / "dashboard"
MANIFEST = read_json(DASH / "manifest.json", None)
SETTINGS = json.loads(os.environ.get("TUNED_HEALTH_SETTINGS") or "{}")
LABEL = (MANIFEST or {}).get("label") or PLUGIN.name

report = Report(PLUGIN.name, f"Dashboard page: {LABEL}", connector="dashboard", kind="dashboard",
                files=[DASH / "manifest.json"] + [DASH / str((MANIFEST or {}).get(k)) for k in ("entry", "css", "api")
                                                 if (MANIFEST or {}).get(k)])


@report.check("files", "Its page files are in place",
              fix="Restore the file named here from the plugin's source or the Hermes backup repo.")
def _files():
    assert isinstance(MANIFEST, dict), "dashboard/manifest.json is missing or is not valid JSON"
    assert MANIFEST.get("name") == PLUGIN.name, f"manifest name {MANIFEST.get('name')!r} does not match the folder"
    missing = [str(MANIFEST[k]) for k in ("entry", "css", "api") if MANIFEST.get(k) and not (DASH / str(MANIFEST[k])).is_file()]
    assert not missing, "missing: " + ", ".join(missing)
    return f"version {MANIFEST.get('version', '?')}"


@report.check("api-compiles", "Its server code has no syntax errors",
              fix="Open the file and fix the syntax error at the line named.")
def _compiles():
    api = (MANIFEST or {}).get("api")
    if not api:
        raise Skip("this page has no server code")
    path = DASH / str(api)
    compile(path.read_text(encoding="utf-8"), str(path), "exec")
    return str(api)


@report.check("dashboard-lists", "The running dashboard has loaded it",
              fix="A page added or changed while the dashboard was running shows after Rescan on the dashboard's "
                  "Plugins page, or after a dashboard restart. If it is still missing, check it is under "
                  "plugins.enabled in ~/.hermes/config.yaml and read the dashboard's log for this plugin's name.")
def _listed():
    base = str(SETTINGS.get("dashboard_url") or "http://127.0.0.1:9119").rstrip("/")
    try:
        with urllib.request.urlopen(base + "/api/dashboard/plugins", timeout=8) as response:
            listed = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise Skip(f"the dashboard at {base} did not answer ({exc})")
    names = [p.get("name") for p in listed if isinstance(p, dict)] if isinstance(listed, list) else []
    assert PLUGIN.name in names, f"the dashboard lists {len(names)} plugins, but not this one"
    return "listed"


report.finish()
