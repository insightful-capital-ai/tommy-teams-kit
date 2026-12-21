# Tommy: a Hermes assistant in Microsoft Teams

Tommy gives a Hermes agent its own Microsoft 365 account and lets it work in Teams as a colleague. A small watcher polls Teams as that account and hands each message to the `hermes` CLI. The owner gets their full Hermes; everyone else gets what the owner allows, by person and by chat.

People can type or send a voice message: voice clips are transcribed on the Mac with Hermes' own speech-to-text (see "Voice messages" in `docs/SETUP.md`).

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
| `hermes/plugins/tuned-memory/` | Optional. Guards shared chats (a sandbox for terminal commands, no private material to other people, holds on outside sends), keeps a record of who each turn was for, adds a fast `recall` search over notes, skills and past chats, and a skill builder. Not installed by `setup.sh`: copy it to `~/.hermes/plugins/`, enable it, and the watcher's `memory_guard` setting (`auto`) starts checking it |
| `hermes/plugins/tuned-health/` | Self-test runner for Hermes, Teams, logins and the watcher |
| `hermes/hooks/tuned-health/` | Runs the health check at each gateway start |
| `microsoft/` | Connects a Microsoft 365 account to Hermes by device-code sign-in |
| `docs/` | Setup guide, and a prompt for creating the separate Teams bot app |

## How the watcher works

- `tommy.py run` is the background service. `python3 -I tommy.py selftest` runs 302 rule tests on a made-up identity and touches no live file.
- Access rules and the owner's commands are plain code. Hermes only sees a message after the rules let it through, so nobody can talk the assistant into changing who it listens to.
- People other than the owner run on three limited Hermes profiles: no tools, look-ups and drafts, or everyday updates. `tools_sync.py` builds those from the owner's own Hermes connectors.
- `access.json` holds who gets what and is read fresh for every message. `access.example.json` shows its shape.
- `transcribe.py` turns a Teams voice clip into text with Hermes' speech-to-text; `transcribe.py --selftest` checks it works.
- `health.py` is the watcher's unit for `tuned-health`. `checkup.py` is a read-only review of its recent work.

## Never in this repo

Sign-ins and keys (`token.json`, `.env`, `auth.json`, token caches, the login vault), `access.json`, `state.json` and logs. `.gitignore` blocks them.
