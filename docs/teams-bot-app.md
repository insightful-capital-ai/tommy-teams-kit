<!-- A prompt to paste into a Claude Code session on the machine that runs the Hermes agent. Fill in every <PLACEHOLDER> first. -->

You're on the machine that runs <PERSON>'s Hermes agent. Set up a Microsoft Teams bot app called "<BOT APP NAME>" so <PERSON> can talk to this machine's Hermes in Teams.

Facts:
- App and bot name: <BOT APP NAME>
- Tenant: <COMPANY>, <TENANT ID>
- Only allowed user: <PERSON>, <THEIR ADDRESS>, directory object ID <THEIR OBJECT ID>
- The Teams CLI sign-in is done by an admin with the <ADMIN ACCOUNT>, the account that should own the bot app. The admin enters the device code; you never see a password.

Rules:
- Never print, log, echo or paste the bot's client secret. Have the Teams CLI write it to a file and move it into Hermes' .env from there. If a command would show it, don't run that command.
- Don't handle passwords. The account owner does every Microsoft sign-in.
- Don't change the Tailscale network's policy or any other machine. If Funnel isn't allowed for this machine, stop and tell me.
- Don't run `hermes update` and don't edit Hermes' own source.
- Don't add anyone other than <PERSON> to the allowed users, and never set TEAMS_ALLOW_ALL_USERS.
- Back up every file before you change it: Hermes' .env, config.yaml and the current Tailscale serve config.
- Don't send a Teams message or an email as a test. <PERSON> sends the first message.

Steps:
1. Read Hermes' own Teams guide first (in the Hermes install: website/docs/user-guide/messaging/teams.md), then tell me in 3 lines what you will change on this machine.
2. Check and report: the operating system, `hermes --version`, `node -v`, `tailscale status`, `hermes gateway status`. If Hermes is missing, stop and tell me. If the gateway is not installed as a background service, tell me and wait before installing it. If this is Windows, tell me now what differs from macOS (paths, the Tailscale command, how the gateway service is installed) before you go on.
3. Look at what Tailscale already serves: `tailscale serve status` and `tailscale funnel status`. Save the current serve config next to Hermes' config as tailscale-serve.bak.json. If something already uses port 443 (for example the Hermes dashboard), move it to port 8443, tailnet only, and update `dashboard.public_url` in Hermes' config.yaml to match. Never put the dashboard on the Funnel port, not even under a path: Funnel is open to the internet.
4. Open the bot port to Microsoft: `tailscale funnel --bg --https=443 http://127.0.0.1:3978`. The messaging endpoint is then `https://<this machine's tailnet name>/api/messages`. Tell me that address.
5. Install the Teams CLI (`npm install -g @microsoft/teams.cli@preview`) and run `teams login` in the background. As soon as the link and code appear, give them to me. Afterwards confirm with `teams status --verbose` that it is signed in as <ADMIN ACCOUNT>.
6. Create the bot. Check `teams app create --help` first, because flags differ between CLI versions. On 3.2.0-preview.3 it is:
   `teams app create --name "<BOT APP NAME>" --endpoint "https://<host>/api/messages" --messaging-mode http --sign-in-audience myOrg --env <a new empty file only this user can read>`
   Hermes' Teams connection is HTTP only, so it must be http mode, not socket. Tell me the app ID and the install link. Don't show the secret.
7. Add four keys to Hermes' .env (keep the file readable by this user only): TEAMS_CLIENT_ID, TEAMS_CLIENT_SECRET and TEAMS_TENANT_ID, taken from the file the CLI wrote (it names them CLIENT_ID, CLIENT_SECRET and TENANT_ID), and TEAMS_ALLOWED_USERS=<THEIR OBJECT ID>. Copy the values file to file without displaying them, then delete the CLI's file.
8. Restart the gateway (`hermes gateway restart`). It can take over a minute to come back. Then check and report each result:
   - `http://localhost:3978/health` returns ok
   - `https://<host>/health` returns ok
   - a POST to `https://<host>/api/messages` with no Microsoft token is rejected with 401
   - the gateway log shows the Teams webhook listening and "teams connected"
   - `teams app doctor <app id>` finds no issues
   - the Hermes dashboard still opens at its address
9. Give me the install link for <PERSON> and these instructions for him: open the link, click Add, send "hi". A newly created bot can take up to 30 minutes before Teams delivers to it, so if nothing comes back he sends it again. Watch the gateway log for his first message and tell me when it was answered.
10. Run `teams logout`, so the admin sign-in doesn't stay on this machine.
11. Write teams-bot.md in the home folder with: the IDs and URLs (no secret), what changed on this machine, the backups and how to undo, the check results, and the client secret's expiry date.

Good to know:
- In a private chat the bot answers every message. In group chats and channels it only answers when @mentioned. `/new` starts a fresh conversation.
- Everyone in TEAMS_ALLOWED_USERS gets this machine's full Hermes with all its tools. There are no access levels on the bot.
- The bot's port listens on the local network too. Posts without a Microsoft token get 401.

Give me a short summary at the end.
