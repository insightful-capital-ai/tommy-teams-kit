# Setting up an assistant for a new account

This puts a Teams assistant like Tommy on a Mac for any Microsoft 365 account and any owner. `setup.sh` does the work; this page says what it needs and what each step changes.

## Before you start

1. **A Mac with Hermes installed**, and the Hermes gateway running as a background service (`hermes gateway status` says it is supervised by launchd). Built on Hermes v0.23.6 and since run on v1.0.0; see "Known limits".
2. **The assistant's own Microsoft 365 account**: a normal user with a Teams licence and a mailbox, for example `robin@yourcompany.com`. The assistant reads and writes Teams as this user.
3. **The owner's account**: the person the assistant works for. The owner gets everything; everyone else gets what the owner allows.
4. **An app registration** in the same tenant (next section), and its tenant ID and client ID.
5. **Whoever can sign in as the assistant's account**, at the keyboard for two sign-ins, with its authenticator if it has one.
6. **A Terminal on that Mac, logged in as the Mac user who owns Hermes.** Not `sudo`, and not another account reaching in: the last step installs a background service for the logged-in user, and Hermes' files belong to that user.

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

It asks for the two accounts, the names, the company, the tenant ID and the client ID, then runs eight steps. It also looks in the Hermes config for the owner's own Microsoft 365 connector and offers what it finds. `./setup.sh --dry-run` shows what would happen and changes nothing. Any step can be run again by name, for example `./setup.sh login`.

Both sign-ins come early, one straight after the other, so the person signing in is only needed for the first few minutes. Everything after step 4 runs unattended.

If it stops partway, fix the cause and run `./setup.sh` again. It keeps the details already given, skips the sign-ins that are already done, and repeats the rest.

| Step | What it does | What it changes |
|---|---|---|
| `files` | Copies the watcher and writes `config.json` | `~/tommy-teams/` |
| `plugins` | Installs and enables `tuned-teams` and `tuned-health`, lists the watcher's self-test | `~/.hermes/plugins/`, `~/.hermes/hooks/`, `~/.hermes/tuned-health/units.json` |
| `connect` | Connects the assistant's mailbox, calendar and files to Hermes. **First sign-in.** Tests the connection, switching to the Mac's own Node if Hermes' Node gets no answer. Restarts the gateway | `~/.hermes/config.yaml` (one `ms365_<name>` entry), `~/.hermes/ms365/<name>/` |
| `login` | Signs the watcher in to Teams. **Second sign-in** | `~/tommy-teams/token.json` |
| `profiles` | Creates the three limited Hermes profiles and fills them from the owner's connectors. Restarts the gateway | `~/.hermes/profiles/tommyguest`, `tommyro`, `tommyrw` |
| `voice` | Speaks a test sentence with the Mac's voice and checks Hermes' speech-to-text writes it back, so voice messages sent in Teams get transcribed. If it fails, switches speech-to-text on, installs Local Whisper and tests again. A cloud provider already chosen in Hermes is left alone | `~/.hermes/config.yaml` (`stt.enabled`, `stt.provider: local`), Hermes' Python packages (`faster-whisper`) |
| `service` | Installs and starts the launchd service | `~/Library/LaunchAgents/<label>.plist` |
| `check` | Runs the watcher's 302 rule tests and the health check | nothing |

**Why two sign-ins.** The Microsoft 365 connector and the Teams watcher are separate programs. The connector keeps its sign-in in its own encrypted store and has no way to hand it to another program, so the watcher needs one of its own. The second one is usually just the code: the browser is still signed in from the first.

For each sign-in the script shows a short code. The account's owner opens Microsoft's sign-in page, enters the code and signs in as the assistant's account. The password is typed on Microsoft's page, never into the script, and the script refuses a sign-in from any other account.

The gateway restarts twice (in `connect` and in `profiles`), and each restart can take over a minute. Anything else that Hermes serves on that Mac, such as its own Teams bot, is offline for that minute.

## After setup

- The owner sends the assistant a private Teams message. `/help` lists the commands; plain words work too ("Sam can use my calendar").
- Everyone else starts with no reach into the owner's tools. Levels run from 0 (blocked) to 4 (same as the owner).
- After the owner adds or removes a Hermes connector, rebuild the profiles: `./setup.sh profiles`. It runs `tools_sync.py` and restarts the gateway.
- After editing `tommy.py` or changing a name in `config.json`, restart the watcher: `launchctl kickstart -k gui/$(id -u)/<label>`.
- `access.json`, `lines.json` and the timings in `config.json` are read fresh and need no restart.

## Voice messages

Anyone the rules let through can send the assistant a Teams voice message instead of typing. The watcher downloads the clip, transcribes it on this Mac with Hermes' own speech-to-text (`transcribe.py`), and answers the words as if they had been typed; the reply shows it was a voice message. A clip from someone the rules would ignore is never downloaded.

This needs Hermes' speech-to-text, and setup does it: the `voice` step tests with a spoken sample and, if that fails, runs `hermes config set stt.enabled true`, `hermes config set stt.provider local` and `hermes pm install --extra stt-whisper` (Local Whisper: free, runs on the Mac, no account or subscription; the model, about 150 MB, downloads on first use), then tests again. If the owner has already chosen a cloud provider in Hermes (Groq or OpenAI, which need their own paid API key; a ChatGPT subscription is not used), setup leaves it alone. No restart is needed: each clip is transcribed in its own process.

The health check has a `voice` line, so a Hermes update that breaks it shows up. If it ever stops working, run `./setup.sh voice` again; to do it by hand, run `hermes tools`, choose **Speech-to-Text**, then **Local Whisper**.

To test by hand: `python3 -I ~/tommy-teams/transcribe.py --selftest` (or `transcribe.py <file.m4a>` for a real clip). A message that could not be transcribed reaches the assistant as "[voice message that could not be transcribed]", and `logs/tommy.log` says why.

## Settings (`config.json`)

| Key | Meaning |
|---|---|
| `tommy_upn`, `owner_upn` | The assistant's account and the owner's account |
| `bot_name`, `bot_full_name`, `owner_name`, `owner_full_name`, `org_name` | The names used in every prompt and reply |
| `names` | Words that count as addressing the assistant in a group chat |
| `tone` | How it writes, for example "a warm, plain-spoken tone" |
| `tenant_id`, `client_id` | The app registration |
| `own_tools` | The Hermes connector for the assistant's own account (`ms365_<name>`) |
| `owner_ms365` | The owner's own Microsoft 365 connector in Hermes, if there is one. Setup finds it: the `ms365…` entry pinned to the owner's address, else `ms365_<owner>`, else the only other one (default `ms365`). Needed for delegates who act in the owner's mailbox or calendar |
| `guest_profile`, `ro_profile`, `rw_profile` | Names of the three Hermes profiles |
| `service_label` | The launchd service name |

`config.example.json` and `access.example.json` show full files. The longer persona text is `templates/persona.md`.

## Known limits

- **One assistant per Hermes install** with the default profile names. A second one on the same Mac needs its own folder (`TOMMY_DIR`), profile names and service label.
- **Pronouns are fixed.** The built-in wording calls the owner and the assistant "he". Changing that means editing the prompt text in `tommy.py`.
- **The connector starts draft-only.** `microsoft/ms365-setup.sh` hides the send and delete tools of the assistant's own account. To let it send from its own mailbox, remove the `tools: exclude:` lines from its entry in `~/.hermes/config.yaml` and rerun the `profiles` step.
- **Other connectors are look-up only until listed.** `connectors.json` (see `connectors.example.json`) gives a connector a friendly name and says which everyday updates a level 3 person may make with it.
- **macOS only.** The service is a launchd agent.
- **Tested more on the older Hermes.** The kit was built on v0.23.6. On a second Mac with v1.0.0 the dry run, `files`, `plugins`, `connect` and `login` worked; `connect` needed the Mac's own Node and `profiles` could not find Hermes' YAML library. Both are handled now (next section), but those two fixes were tested on v0.23.6 and against a stand-in Hermes, and `service` and `check` have not been confirmed on v1.0.0 yet.

## If a step stops

- **`connect` gets no answer, then "Trying the Mac's Node".** Hermes starts a plain `npx` with the Node it ships with, and on some versions the Microsoft 365 connector never answers under it (the test waits 90 seconds). The script then rewrites the entry with the full path of the Mac's own `npx`, which Hermes leaves alone, and tests again. To choose the Node yourself: `MS365_NPX=/full/path/to/npx ./setup.sh connect`. If the Mac has no Node of its own, install one (for example `brew install node`) and run the step again.
- **`profiles` says PyYAML was not found.** `tools_sync.py` needs the YAML library that comes with Hermes. It looks in this Python, then asks Hermes' own start-up module, then searches `~/.hermes` for it. If all three miss, run it with the Python Hermes uses, which is the first item printed by `hermes --print-runtime-command`. Until this step succeeds the three profiles exist but are empty, so only the owner gets anything useful.
- **A sign-in ends on "Approval required".** Do not submit the request. The app registration is missing a permission or the organisation's consent; see the section above. The second sign-in asks for `Chat.Read`, `ChatMember.Read` and `Presence.ReadWrite`, which the first does not, so it can appear at either one.
- **`service` says there is no desktop session.** Log in to the Mac as the user who owns Hermes and run `./setup.sh service` there.
- **After any stop, run `./setup.sh` again.** It does not ask for the details twice, `connect` skips an account that is already connected and `login` skips a watcher that is already signed in. A single step can also be run by name; `./setup.sh login` always asks for a new code.

## The Teams bot app (optional, separate)

Hermes can also be reached through its own Teams bot app, which gives everyone on its allowed list the full Hermes with no levels. `docs/teams-bot-app.md` is a prompt for a Claude Code session on the target machine that sets one up.
