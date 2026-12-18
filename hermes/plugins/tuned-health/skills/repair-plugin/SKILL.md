---
name: repair-plugin
description: Repair a Hermes plugin or connector that is failing its tuned-health check, usually after a Hermes update.
version: 0.1.0
platforms: [macos, linux]
---

# Repair a failing plugin

Use this when `/health` (or a health alert) reports something failing, or when someone asks you
to fix a `tuned-*` plugin, Tommy, or a connector.

## What you are working with

- **Units.** Everything checked is a unit: a plugin under `~/.hermes/plugins/<name>/` with a
  `health.py`, a connector check under `~/.hermes/plugins/tuned-health/checks/`, or an outside
  program listed in `~/.hermes/tuned-health/units.json` (for example Tommy in `~/tommy-teams/`).
- **Results.** `~/.hermes/plugin-data/tuned-health/status.json` is the latest run.
- **Briefs.** `~/.hermes/plugin-data/tuned-health/repairs/<unit>.md` exists for each failing unit.
  It names the failed checks, what happened, where to look, the Hermes version now and at the
  last full pass, and the unit's files.

## Steps

1. Read the brief for each failing unit. If there is none, run `hermes tuned-health run` first.
2. If several units fail, fix them in this order, because later ones depend on earlier ones:
   `hermes`, then connectors (`teams`, `logins`), then plugins, then outside units.
3. Reproduce the failure for one unit: `hermes tuned-health run --unit <unit> --no-alert`.
4. Find the cause. If the brief says Hermes changed since the last full pass, start there: read
   what the failing check uses, then read the current plugin guide for that hook or call
   (`~/.hermes/hermes-agent/website/docs/developer-guide/plugins/index.md`, and
   `website/docs/user-guide/features/hooks.md` for hooks). `git -C ~/.hermes/hermes-agent log --oneline -20`
   shows what the update brought in.
5. Fix the unit's own files. Keep the change as small as the cause.
6. Run the unit's check again with `--full`. Repeat until it passes.
7. Run everything once: `hermes tuned-health run --full --no-alert`.
8. Tell the person what broke, what you changed and in which file, and what you could not verify.

## Rules

- **Never edit Hermes's own source** under `~/.hermes/hermes-agent`. An update would undo it, and
  it is what the health check exists to avoid. If something can only be fixed there, stop and say so.
- **Documented hooks only.** Do not patch, wrap or replace Hermes internals from a plugin. If the
  hook a plugin relied on is gone and nothing documented replaces it, say that plainly and
  propose the nearest thing that is documented.
- **A check can be the thing that is wrong.** If Hermes moved something harmlessly and the plugin
  still works, fix the check in that unit's `health.py`, and say you changed a check, not the plugin.
- **Never weaken a check to get a pass.** Do not delete a failing check, turn a failure into a
  warning, or loosen what it asserts unless the thing it tested is truly no longer needed.
- **Restarts interrupt people.** A plugin's Python only reloads with `hermes gateway restart`.
  Ask first if someone may be mid-conversation, and say that a restart is needed if you leave it.
- **Secrets stay secret.** Never print tokens, `.env` values or `auth.json` contents. Tommy's
  `~/tommy-teams/token.json` is never read out, copied or backed up.
- **Sign-ins are the person's to do.** If a login expired, tell them to reconnect it from Logins
  on the dashboard. Do not try to sign in for them.

## Writing or changing a health.py

`~/.hermes/plugins/tuned-health/checklib.py` documents the format at the top of the file. Each
check should test one thing the plugin depends on, name it in plain words, and give a `fix=`
pointer that tells the next repairer where to look.
