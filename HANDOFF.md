# Handoff: Horaya Bot

Discord bot for one server (discord.py, Flask). Read `README.md` for features and hosting.
Runs on Wispbyte. Auto Update pulls `main` on every start: push, then Restart. Ask the owner before a deploy.

## Active tasks

- Activity Controller phone control (Phase 5): task file `handoffs/phase5-phone-control.md` in `C:\Users\child\PROJECTS\DiscordActivityController`

## Key facts

- `BOT_ROLE=main` runs everything; `backup` is voice only.
- Owner-only commands check `OWNER_ID`. Others get "Sorry, i only serve rara".
- The Flask keep-alive server also serves `/mystar` (My Star PC program) and `/activity/sync` (Activity Controller).
- Secrets live only in the host `.env`: `MYSTAR_SECRET`, `ACTIVITY_SECRET`.
- Tests: `python -m pytest -q tests`.

## Where to look

- `bot.py` (start, web server), `mystar.py`, `activity.py`, `scrim.py`, `plan.md` (scrim design).
