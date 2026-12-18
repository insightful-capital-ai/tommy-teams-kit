# tuned-teams

Tap-to-choose cards in Microsoft Teams for the Hermes bot's settings commands.

| Send | You get |
|---|---|
| `/model` | A card with the models on the list. Tapping one sends Hermes's own `/model <name> --provider <provider>`. |
| `/reasoning` | A card for how hard the model thinks: Low, Medium, High, Max. |
| `/fast` | A card for Normal or Fast replies. |
| `/model chatgpt`, `/chatgpt`, `/claude` | Switches straight away, by short name. |

The cards only send Hermes's own commands, as if you had typed them, so Hermes does the switching
and writes the confirmation. On other platforms the same commands answer with a text list.

## The model list

`catalog.default.json` here is the default. To change it, copy it to
`~/.hermes/tuned-teams/catalog.json` and edit the copy: a Hermes or plugin update never touches
that file. Tommy (`~/tommy-teams`) reads the same list, so a model added there shows up for both.

## How it plugs in

Documented Hermes plugin hooks only; nothing in Hermes's own source is changed.

- `register_command`: the card commands `/models`, `/effort`, `/speed`.
- `pre_gateway_dispatch`: turns a bare `/model`, `/reasoning` or `/fast` into its card command, and a
  short name into the exact switch command.
- `register_platform_handler("teams", ...)`: receives the Teams app at connect, to post the cards.

## Hermes's own cards (approval buttons)

Hermes's Teams connector posts its own cards (the Once / Always / Deny approval prompt, "are you
sure" prompts) through `app.activity_sender`, which Teams SDK 2.1 no longer has. Every one failed
with `'App' object has no attribute 'activity_sender'` and arrived as plain text. At connect this
plugin adds a small stand-in that forwards those cards to `App.send`. It is added only when the app
has no sender of its own, so it steps aside once the SDK or Hermes fixes this.

## Health

`health.py` is run by tuned-health: the rewrite rules, the cards, the hooks above still existing,
the Teams SDK still accepting the cards, the approval-card stand-in, and, in the running gateway,
that `/models` answers, Teams handed over its app, and no approval card has failed to send. Run it with `hermes tuned-health run --unit tuned-teams`.
