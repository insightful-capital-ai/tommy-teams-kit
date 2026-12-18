# tuned-health

Tells you whether Hermes's plugins and connectors are working, and what to fix when one is not.
It runs every time the gateway starts, so a Hermes update that breaks something is caught at once.

## See the result

- In a chat with Hermes: `/health` (latest result), `/health run` (check now), `/health full`, `/health fix`.
- Dashboard: the Health page.
- Terminal: `hermes tuned-health status`, `hermes tuned-health run [--full] [--unit NAME] [--no-alert]`.
- If Hermes itself will not start: `python3 -I ~/.hermes/plugins/tuned-health/runner.py`. The runner
  uses the standard library only and imports nothing from Hermes.

A quick check makes no model calls. A full check also sends each model one word and proves which
model answered; it runs automatically when the Hermes version has changed since the last full pass.

## What is checked

Everything checked is a "unit". Each unit runs in its own process, so one broken test cannot hide another.

| Unit | Where its test lives |
|---|---|
| `hermes`, `teams`, `logins` (connectors) | `checks/*.py` in this folder |
| A plugin with its own test, such as `tuned-teams` | `health.py` in that plugin's folder |
| A `tuned-*` dashboard page with no test of its own | `generic/dashboard_plugin.py` |
| A program outside Hermes, such as Tommy | listed in `~/.hermes/tuned-health/units.json` |

## Add a test to a plugin

Put a `health.py` in the plugin's folder. `checklib.py` documents the format at the top; the short
version is: one function per thing the plugin depends on, a plain-words title, and a `fix=` line
saying where to look. Run it with `hermes tuned-health run --unit <plugin folder name>`.

## When something fails

- `~/.hermes/plugin-data/tuned-health/status.json` holds the latest result.
- `~/.hermes/plugin-data/tuned-health/repairs/<unit>.md` is a repair brief per failing unit: what
  failed, the error, the Hermes version now and at the last full pass, and the files involved.
- `/health fix` hands those briefs to Hermes with the `tuned-health:repair-plugin` skill, which fixes
  the plugin (never Hermes's own source) and re-runs the check to prove it.

## Settings

`~/.hermes/tuned-health/settings.json`:

- `alert_targets`: where a failure, and the all-clear after it, is sent. Each entry is a
  `hermes send` target; `"teams"` is the Teams home chat. An empty list sends nothing.
- `alert_repeat_hours`: how long before the same failure is sent again (default 24).
- `dashboard_url`: where the dashboard listens on this machine.

## Run at every gateway start

`~/.hermes/hooks/tuned-health/` holds a Hermes gateway hook (a copy of `startup-hook/` here). It is
separate from the plugin loader on purpose: the check still runs if an update breaks plugin loading.
It waits 75 seconds for the connectors to come up, then runs `runner.py --mode auto`.
