# Setting up an assistant for a new account

This puts a Teams assistant like Tommy on a Mac for any Microsoft 365 account and any owner. `setup.sh` does the work; this page says what it needs and what each step changes.

## Before you start

1. **A Mac with Hermes installed**, and the Hermes gateway running as a background service (`hermes gateway status` says it is supervised by launchd). Built and run on Hermes v0.23.6.
2. **The assistant's own Microsoft 365 account**: a normal user with a Teams licence and a mailbox, for example `robin@yourcompany.com`. The assistant reads and writes Teams as this user.
3. **The owner's account**: the person the assistant works for. The owner gets everything; everyone else gets what the owner allows.
4. **An app registration** in the same tenant (next section), and its tenant ID and client ID.
5. **Whoever can sign in as the assistant's account**, at the keyboard for two sign-ins, with its authenticator if it has one.

## The Microsoft app registration

Both sign-ins use one app registration and the device-code flow. There is no client secret. This section is written from what the code asks Microsoft for; check it against your tenant's own rules.

In the Microsoft Entra admin centre, under App registrations:

1. New registration, accounts in this organisation only. No redirect address is needed.
2. Authentication: turn on "Allow public client flows". Device-code sign-in does not work without it.
3. API permissions, Microsoft Graph, delegated:
   - For Teams (the watcher): `User.Read`, `User.ReadBasic.All`, `Chat.ReadBasic`, `Chat.Read`, `Chat.ReadWrite`, `ChatMember.Read`, `ChatMessage.Send`, `Presence.ReadWrite`, `offline_access`
   - For mail, calendar, tasks and files (the Hermes connector): `Mail.ReadWrite`, `Mail.ReadWrite.Shared`, `Mail.Send`, `Mail.Send.Shared`, `Calendars.ReadWrite`, `Calendars.ReadWrite.Shared`, `Tasks.ReadWrite`, `Sites.ReadWrite.All`, `Chat.Create`
4. If your tenant requires it, an administrator grants consent for the organisation. A sign-in that ends on "Approval required" means this step is still missing.

An organisation that already has such an app can reuse it for every assistant: only the account changes.

## Run it

```bash
./setup.sh
```

It asks for the two accounts, the names, the company, the tenant ID and the client ID, then runs seven steps. `./setup.sh --dry-run` shows what would happen and changes nothing. Any step can be run again by name, for example `./setup.sh login`.

| Step | What it does | What it changes |
|---|---|---|
| `files` | Copies the watcher and writes `config.json` | `~/tommy-teams/` |
| `plugins` | Installs and enables `tuned-teams` and `tuned-health`, lists the watcher's self-test | `~/.hermes/plugins/`, `~/.hermes/hooks/`, `~/.hermes/tuned-health/units.json` |
| `connect` | Connects the assistant's mailbox, calendar and files to Hermes. **First sign-in.** Restarts the gateway | `~/.hermes/config.yaml` (one `ms365_<name>` entry), `~/.hermes/ms365/<name>/` |
| `profiles` | Creates the three limited Hermes profiles and fills them from the owner's connectors. Restarts the gateway | `~/.hermes/profiles/tommyguest`, `tommyro`, `tommyrw` |
| `login` | Signs the watcher in to Teams. **Second sign-in** | `~/tommy-teams/token.json` |
| `service` | Installs and starts the launchd service | `~/Library/LaunchAgents/<label>.plist` |
| `check` | Runs the watcher's 220 rule tests and the health check | nothing |

For each sign-in the script shows a short code. The account's owner opens Microsoft's sign-in page, enters the code and signs in as the assistant's account. The password is typed on Microsoft's page, never into the script, and the script refuses a sign-in from any other account.

## After setup

- The owner sends the assistant a private Teams message. `/help` lists the commands; plain words work too ("Sam can use my calendar").
- Everyone else starts with no reach into the owner's tools. Levels run from 0 (blocked) to 4 (same as the owner).
- After the owner adds or removes a Hermes connector, rebuild the profiles: run `tools_sync.py` with Hermes' Python (the script prints the exact line when it finishes), then `hermes gateway restart`.
- After editing `tommy.py` or changing a name in `config.json`, restart the watcher: `launchctl kickstart -k gui/$(id -u)/<label>`.
- `access.json`, `lines.json` and the timings in `config.json` are read fresh and need no restart.

## Settings (`config.json`)

| Key | Meaning |
|---|---|
| `tommy_upn`, `owner_upn` | The assistant's account and the owner's account |
| `bot_name`, `bot_full_name`, `owner_name`, `owner_full_name`, `org_name` | The names used in every prompt and reply |
| `names` | Words that count as addressing the assistant in a group chat |
| `tone` | How it writes, for example "a warm, plain-spoken tone" |
| `tenant_id`, `client_id` | The app registration |
| `own_tools` | The Hermes connector for the assistant's own account (`ms365_<name>`) |
| `owner_ms365` | The owner's own Microsoft 365 connector in Hermes, if there is one (default `ms365`). Needed for delegates who act in the owner's mailbox or calendar |
| `guest_profile`, `ro_profile`, `rw_profile` | Names of the three Hermes profiles |
| `service_label` | The launchd service name |

`config.example.json` and `access.example.json` show full files. The longer persona text is `templates/persona.md`.

## Known limits

- **One assistant per Hermes install** with the default profile names. A second one on the same Mac needs its own folder (`TOMMY_DIR`), profile names and service label.
- **Pronouns are fixed.** The built-in wording calls the owner and the assistant "he". Changing that means editing the prompt text in `tommy.py`.
- **The connector starts draft-only.** `microsoft/ms365-setup.sh` hides the send and delete tools of the assistant's own account. To let it send from its own mailbox, remove the `tools: exclude:` lines from its entry in `~/.hermes/config.yaml` and rerun the `profiles` step.
- **Other connectors are look-up only until listed.** `connectors.json` (see `connectors.example.json`) gives a connector a friendly name and says which everyday updates a level 3 person may make with it.
- **macOS only.** The service is a launchd agent.
- The setup script has been exercised step by step in a sandbox and as a dry run. It has not yet been run start to finish on a second machine.

## The Teams bot app (optional, separate)

Hermes can also be reached through its own Teams bot app, which gives everyone on its allowed list the full Hermes with no levels. `docs/teams-bot-app.md` is a prompt for a Claude Code session on the target machine that sets one up.
