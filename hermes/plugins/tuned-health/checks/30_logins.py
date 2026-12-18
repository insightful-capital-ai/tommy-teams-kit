"""Model logins: can Hermes still reach each model people can pick?

Quick mode only looks for a saved sign-in. Full mode sends each model one tiny message
("reply pong"), which is the only check here that spends tokens.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.environ.get("TUNED_HEALTH_LIB") or str(Path(__file__).resolve().parent.parent))

from checklib import (HERMES_HOME, Report, Warn, clean, read_json, result_text, run_hermes,  # noqa: E402
                      session_model)

TEAMS_PLUGIN = HERMES_HOME / "plugins" / "tuned-teams"
report = Report("logins", "Model logins (Claude and ChatGPT)", kind="connector",
                files=[HERMES_HOME / "auth.json", HERMES_HOME / "config.yaml"])


def models():
    """Hermes's default model, then every model on the tuned-teams list."""
    found, seen = [], set()

    def add(label, provider, model, key):
        if provider and model and (provider, model) not in seen:
            seen.add((provider, model))
            found.append({"label": label, "provider": provider, "model": model, "key": key})

    try:
        import yaml
        cfg = (yaml.safe_load((HERMES_HOME / "config.yaml").read_text(encoding="utf-8")) or {}).get("model") or {}
        add("the default model", str(cfg.get("provider") or ""), str(cfg.get("default") or cfg.get("model") or ""), "default")
    except Exception:
        pass
    if (TEAMS_PLUGIN / "core.py").is_file():
        sys.path.insert(0, str(TEAMS_PLUGIN))
        try:
            import core
            for entry in core.load_catalog()["models"]:
                add(entry["label"], entry["provider"], entry["model"], entry["key"])
        except Exception:
            pass
    return found


MODELS = models()


@report.check("signed-in", "A sign-in is saved for every provider in use",
              fix="Open Logins on the dashboard, or run `hermes auth` / `hermes model`, and sign in to the "
                  "provider named here.")
def _signed_in():
    assert MODELS, "could not read Hermes's default model from config.yaml"
    pool = (read_json(HERMES_HOME / "auth.json", {}) or {}).get("credential_pool") or {}
    providers = sorted({m["provider"] for m in MODELS})
    unknown = [p for p in providers if not pool.get(p)]
    if unknown:
        # A provider can also be signed in through an API key in .env, which is not listed here.
        raise Warn("no saved sign-in found for: " + ", ".join(unknown) + " (fine if it uses an API key)")
    return ", ".join(providers)


def make_answer_check(entry):
    @report.check(f"answers-{entry['key']}", f"{entry['label'][:1].upper()}{entry['label'][1:]} answers ({entry['model']})", full=True, live=True,
                  fix=f"Run: hermes chat -Q --oneshot --provider {entry['provider']} -m {entry['model']} -q hi  "
                      "and read the error. An expired sign-in is fixed from Logins on the dashboard; a model "
                      "that was retired is fixed in the tuned-teams model list.")
    def _answers():
        # Hermes keeps a conversation on the model it started with, so each model has its own probe.
        session = "tuned-health-probe-" + re.sub(r"[^A-Za-z0-9.-]+", "-", entry["provider"] + "-" + entry["model"])
        # Same call shape Tommy uses. A plain `-Q` call refuses a named conversation that carries -m.
        code, out, err = run_hermes(
            ["chat", "--oneshot", "--format", "stream-json", "--provider", entry["provider"], "-m", entry["model"],
             "-t", "", "--continue", session, "--create-if-missing", "--query-file", "-"], timeout=150,
            stdin_text="This is an automatic health check. Reply with exactly one word: pong")
        said = result_text(out)
        assert code == 0 and "pong" in said.lower(), (
            f"no answer from {entry['model']} on {entry['provider']} (exit {code}): "
            f"{(said or clean(err) or clean(out))[-400:] or 'nothing returned'}")
        real = session_model(session)
        if real is None:
            raise Warn("it answered, but Hermes did not say which model the conversation is on")
        assert real == (entry["model"], entry["provider"]), (
            f"asked for {entry['model']} ({entry['provider']}) but the conversation is on {real[0]} ({real[1]})")
        return f"answered as {real[0]}"
    return _answers


for _entry in MODELS:
    make_answer_check(_entry)

report.finish()
