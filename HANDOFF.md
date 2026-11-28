# Handoff: Horaya Bot

Discord bot for one server (discord.py, Flask). Read `README.md` for features and hosting.
Runs on Wispbyte (server `horaya-backup` is the main bot). Auto Update pulls `main` on every start: push, then Restart. Ask the owner before a deploy.

## Active tasks

- Horali friend app (`/horali`): task file in `../MyStarActivity/handoffs/horali-friend-app.md`

## Key facts

- `BOT_ROLE=main` runs everything; `backup` is voice only.
- Owner-only commands check `OWNER_ID`. Others get "Sorry, i only serve rara".
- The Flask keep-alive server also serves `/mystar` (My Star PC program) and `/activity/sync` (Activity Controller).
- Secrets live only in the host `.env`: `MYSTAR_SECRET`, `ACTIVITY_SECRET`. `/horali` reads `HORALI_KEY`, `HORALI_USERS`, `HORALI_DEFAULT_STATUS`.
- Tests: `python -m pytest -q tests`.

## Where to look

- `bot.py` (start, web server), `mystar.py`, `activity.py`, `scrim.py`, `plan.md` (scrim design).
