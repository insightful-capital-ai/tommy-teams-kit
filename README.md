# Tommy: a Hermes assistant in Microsoft Teams

Tommy gives a Hermes agent its own Microsoft 365 account and lets it work in Teams as a colleague. A small watcher polls Teams as that account and hands each message to the `hermes` CLI. The owner gets their full Hermes; everyone else gets what the owner allows, by person and by chat.

The account, the owner and every name come from settings, so it can be set up for any Microsoft 365 login.

## Set it up

```bash
./setup.sh
```

`docs/SETUP.md` lists what you need first (Hermes on a Mac, the assistant's account, an app registration) and what each step changes. `./setup.sh --dry-run` shows the steps without changing anything.

Nobody types a password into anything here. The two Microsoft sign-ins show a code that the account's owner enters on Microsoft's own page.

## What is where

| Folder | What it holds |
|---|---|
| `setup.sh` | Installs everything for one account and owner |
| `tommy-teams/` | The watcher (`tommy.py`), its helpers, templates and example settings |
| `hermes/plugins/tuned-teams/` | Teams cards for `/model`, `/reasoning`, `/fast`, and the approval-card fix |
| `hermes/plugins/tuned-health/` | Self-test runner for Hermes, Teams, logins and the watcher |
| `hermes/hooks/tuned-health/` | Runs the health check at each gateway start |
| `microsoft/` | Connects a Microsoft 365 account to Hermes by device-code sign-in |
| `docs/` | Setup guide, and a prompt for creating the separate Teams bot app |

## How the watcher works

- `tommy.py run` is the background service. `python3 -I tommy.py selftest` runs 220 rule tests on a made-up identity and touches no live file.
- Access rules and the owner's commands are plain code. Hermes only sees a message after the rules let it through, so nobody can talk the assistant into changing who it listens to.
- People other than the owner run on three limited Hermes profiles: no tools, look-ups and drafts, or everyday updates. `tools_sync.py` builds those from the owner's own Hermes connectors.
- `access.json` holds who gets what and is read fresh for every message. `access.example.json` shows its shape.
- `health.py` is the watcher's unit for `tuned-health`. `checkup.py` is a read-only review of its recent work.

## Never in this repo

Sign-ins and keys (`token.json`, `.env`, `auth.json`, token caches, the login vault), `access.json`, `state.json` and logs. `.gitignore` blocks them.
