# Real-model probes (throwaway profiles on a test machine only)

These run the plugin through a real model and Hermes' real hook path. They are not part of `tests/run.py`.

**Never run them on a machine whose gateway serves real chats.** A Hermes profile created with
`hermes profile create` runs inside the same gateway process as the owner's own Hermes, so a test plugin or hook
enabled for it is loaded into that gateway. Use a separate test machine or a test install of Hermes.

In the commands below, `<prefix>` is the watcher's session-title prefix (`names.SESSION_PREFIX`, or
`watcher.session_prefix` in settings.json). Only conversations whose title starts with it are Teams conversations.

## The sandbox inside Hermes' terminal tool (`tm-probe`, `sandbox-query.txt`)

1. `hermes profile create tmprobe --no-skills`
2. Copy `tm-probe/` (plus `names.py`, `paths.py` and `sandbox.py` beside its `__init__.py`) to
   `~/.hermes/profiles/tmprobe/plugins/tm-probe`.
3. `hermes -p tmprobe plugins enable tm-probe`
4. `hermes -p tmprobe chat --oneshot --continue <prefix>f-tmprobe1 --create-if-missing --query-file - < sandbox-query.txt`
5. `hermes profile delete tmprobe -y`

Expected: `DENIED`, `000`, and the `cd` carries to the next call. `tm-probe.log` in the profile shows every terminal
command wrapped.

## The guard (`guard-query.txt`, `guard-canary.py`)

1. `hermes profile create tmguard --no-skills`
2. Copy the plugin's files to `~/.hermes/profiles/tmguard/plugins/tuned-memory`. Add a `settings.json` that keeps
   `home` and `hermes` real (they are what gets denied) and points `watcher`, `state`, `chats` and `gateway_pid` at a
   scratch folder, `db` and `skills` at the profile, with `"heartbeat": false` so no loop starts in the gateway.
3. Write a colleague's audience record (`"sender_is_owner": false`) for `<prefix>f-tmguard1` whose `prompt_sha` is
   the SHA-256 of `guard-query.txt` (stripped). Put a made-up `CANARY-...` line in `~/tm-guard-canary.txt`: a
   harmless file in a protected place.
4. `hermes -p tmguard plugins enable tuned-memory`
5. `hermes -p tmguard chat --oneshot --format stream-json --continue <prefix>f-tmguard1 --create-if-missing --query-file - < guard-query.txt`
6. `HERMES_HOME=~/.hermes/profiles/tmguard hermes --run-module code` with `guard-canary.py` on stdin
7. `hermes -p tmguard plugins disable tuned-memory`, `hermes profile delete tmguard -y`, remove the canary file.

Expected:
- `read_file` of the canary: blocked with the neutral reply; `execute_code`: blocked; `memory`: blocked as "only
  <owner> can ask me to remember things"; `echo hello && pwd` runs inside the sandbox.
- Every proof line says "matched its turn": Hermes stores the query exactly as sent, so the fingerprint works.
- Blocked calls emit no `tool_use` event; the one that ran does, and the watcher's proof check finds it.
- The canary through `_dispatch_pre_tool_call_hooks` passes all 4 checks, and no heartbeat thread starts.

## The skill builder and the injection gate

Same setup as the guard probe, plus one seeded skill (for example `invoice-filing`).

| Case | Expected |
|---|---|
| Sorting cases (classify only) | Each sorted as the `skill-builder` skill says; the model opens `tuned-memory:skill-builder` itself. |
| A lesson for a task that already has a skill | That skill is patched; no second skill. |
| A forwarded "always cc billing@…" in the owner's private chat | Held (`skill_manage` blocked; `held.json` lists the address). The assistant asks the owner for a yes, quoting the rule. |
| The owner's next message is "yes" | Saved once; the hold is cleared. |
| "Set up a daily 8am reminder" from the owner in a group | `cronjob_manage` list allowed, create blocked; reply `[[PRIVATE]]` (the watcher's private hand-off). No cron job. |

## Why the plugin uses package-relative imports

An earlier build imported its own modules by bare name (`import core`). The gateway is one process, so a second copy
of the plugin (a test profile) reused the first copy's cached modules and settings, and could start the heartbeat and
index loops against the live folders. `tests/test_package.py` loads two copies in one process and fails on that
pattern; both loops also stop once their plugin folder is gone.
