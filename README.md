# Horaya Bot

Horaya is a Discord bot made for one server. She sits in a voice channel around the clock, runs MLBB scrim team draws
with a spinning wheel, explains slang on request, and sends daily hosting reminders. Built with `discord.py`, Pillow
and Flask.

A second copy, **Horaya 2**, runs on another host as a backup so the voice channel never empties.

## Features

### Voice presence
- **24/7 voice channel sitter:** stays connected to one voice channel.
- **Auto-reconnect:** handles voice gateway drops and Discord node rotations without getting stuck in
  session-invalidated (4006) loops.
- **Channel recovery:** goes back to her channel if someone moves her.

### Scrim wheel (owner runs it, anyone can join)
- `/scrim start` opens a lobby with **Join** and **Leave** buttons, and the player list updates live.
- `/scrim wheel` spins an animated wheel and drops one player into Blue or Red (Blue, Red, Blue...) until both
  teams have 5. The wheel spins inside the message under the team list, then stops on a still picture.
- `mode:automatic` keeps spinning on its own with 3 seconds between picks. `mode:pause` and `mode:continue` stop
  and resume it, and `mode:reroll` redoes the last pick.
- `/scrim add` and `/scrim remove` change who is in, and `/scrim end` closes the scrim.
- Only the final message pings the players, with the finished teams and anyone left on the bench.
- Fewer than 10 players is fine; the teams just come out uneven.
- Picks are fully random (`random.SystemRandom`). The scrim survives a restart (`scrim_state.json`).

### Explain and answer (AI, owner only)
- Ping Horaya with the word `explain` while replying to a message, and she explains its slang or references in a few
  sentences.
- Put a word in quotes (`@Horaya explain "instalment"`) to explain just that word. Any other words after `explain`
  are a question about the message ("explain what they meant").
- `@Horaya answer` replying to a message answers the question in it instead of explaining it.
  `@Horaya answer <question>` answers a question typed right there. If both words are in a message, the first one wins.
  She can't look things up, so for news, prices or live info she says her answer may be out of date.
- Anyone else gets "Sorry, i only serve rara".
- Answers come from Claude Haiku through headless Claude Code on the owner's Claude plan, with no tools enabled.

### my_star activity toggle (owner only)
- `/mystar` has 3 optional options: `power` (on/off; `on` again re-sends the card), `status` (the line under
  my_star's name, 2 to 128 characters) and `reset_status` (True = default line). Use any mix, for example
  `/mystar power:on status:Watchparty`. With no options it shows the current state. The default is off, and the
  state is saved in `mystar_state.json`.
- The card itself comes from the owner's PC (the `my-star-activity` repo). That program asks `GET /mystar` every
  15 seconds with the `X-Mystar-Key` header.
- Set `MYSTAR_SECRET` in the host's `.env` (main bot only) to the same value as on the PC. Without it, `/mystar`
  returns 404.

- `POST /mystar` with the same key and `{"on": true|false}` is the "set" call. The Activity Controller uses it, so
  its My Star switch and `/mystar` are one switch.

### Horali activity for friends (allow-list)
- `/horali` has the same options as `/mystar`. Each friend has their own state in `horali_state.json`.
- Only Discord IDs in `HORALI_USERS` (host `.env`, comma list) can use it. Others get "Sorry, i only serve rara".
- The card comes from `Horali.exe` on the friend's PC (the `my-star-activity` repo, `horali/` folder). It asks
  `GET /horali/<user_id>` every 15 seconds with the `X-Horali-Key` header. The answer holds the state and Horali's
  profile (name and avatar). Horaya reads the profile with its own bot token and keeps it for 10 minutes.
- Host `.env` (main bot only): `HORALI_KEY` (same value as in the `.exe`; not a real secret), `HORALI_USERS`, and
  `HORALI_DEFAULT_STATUS` (the line when a friend has not set one). Without `HORALI_KEY`, the route returns 404.

### Activity Controller from the phone (owner only)
- The Activity Controller on the owner's PC (the `discord-activity-controller` repo) picks which activity card shows.
  Every 15 seconds it sends its list to `POST /activity/sync` with the `X-Activity-Key` header and collects the
  changes that wait for it.
- `/activity` with no options shows the list, the status of each row and what shows now.
- `/activity source:<name>` with `power:on|off`, `pin:1h|off` or `move:top|up|down` changes the list. The PC applies
  it in about 15 seconds. `source` has autocomplete from the last list.
- `/activity window:open` opens the controller window on the PC. `window:close` sends it back to the tray
  (the app keeps running, so the cards keep working).
- When the PC is off, `/activity` says "the controller is offline", shows the last list and changes nothing.
  My Star `power` is the exception: it sets the `/mystar` state at once.
- Set `ACTIVITY_SECRET` in the host's `.env` (main bot only) to the same value as in the controller's `horaya.json`.
  Without it, `/activity/sync` returns 404.

### Quick moderation (owners only)
- Type `horaya timeout <name> <time> [reason]` (or `horaya mute ...`) in any readable channel to time out a member.
  Time values support `s`, `m`, `h`, `d`, and `w`, plus combined times like `1h30m` or `1h 30m` (up to Discord's 28-day limit).
- Type `horaya untimeout <name> [reason]` (or `horaya unmute ...`) to remove a timeout without a time value.
- Reply to a member's message with `horaya timeout 10m [reason]` or `horaya untimeout [reason]` to skip typing their name.
- Searches every member's server nickname, main profile name, and username (ignoring case, accents, and fancy fonts).
  When a partial name matches uniquely, Horaya acts at once; on ties or close typos, she shows 1-click buttons.
- Only `OWNER_IDS` (Hora and Lumi) can run it; anyone else gets "Sorry, i only serve rara".
  Discord still blocks timeouts on the server owner, admins, or anyone whose top role is at or above Horaya's top role.

### Chat trigger
- Listens in one text channel for `hora?` / `Hora?`, keeps the capitalization, and supports custom user pings.

### Daily hosting reminder
- Sends hourly DM reminders from **19:00 to 00:00 UTC+7** to renew the free hosting lease.
- A persistent **"Yes, I've done the heartbeat"** button confirms the day, disables itself and stops the reminders
  until the next cycle.
- State is saved to `reminder_state.json` with atomic writes, so it survives restarts.
- `REMINDER_TEST=1` sends a test reminder right away on startup.

### Keep-alive server
- A small Flask health check on `/` that picks up `PORT` or Pterodactyl's `SERVER_PORT`, for hosts like Kerit Cloud,
  Koyeb or Render.

## Running one bot or two

The same code runs both bots. `BOT_ROLE` picks the mode:

| `BOT_ROLE` | What runs | Needed env vars | Privileged Intents |
|---|---|---|---|
| `main` (default) | everything above | `DISCORD_TOKEN`, `VOICE_CHANNEL_ID`, `CHAT_CHANNEL_ID` | Message Content + Server Members |
| `backup` | voice presence only | `DISCORD_TOKEN`, `VOICE_CHANNEL_ID` | not needed |

Run the `backup` bot as a separate Discord application on a different host. If the main bot drops for a few
seconds, the backup keeps the voice channel from emptying, so the channel timer is not reset.

### Mic and speaker icons

`VOICE_MUTED=0` (default) joins with the mic and speaker icons on. `VOICE_MUTED=1` joins muted and deafened, and
Discord then sends the bot no channel audio at all. The bot never plays, records or processes audio in either
mode; it has no audio code.

### Explain feature setup

1. On your own PC, run `claude setup-token` and copy the token it prints (it uses your Claude plan's limits).
2. Put it in the host's `.env` as `CLAUDE_CODE_OAUTH_TOKEN=...` (main bot only).
3. Restart. On first start the bot downloads Claude Code into `.claude-bin/` (about 330 MB of disk).

Each answer runs one `claude -p` process that peaks at about 210 MB of RAM, so the main bot needs a host with
512 MB (a 256 MB host runs out of memory). The token can spend your plan, so keep it only in `.env`.

### CPU use

Free hosts may stop a server that uses too much CPU (Wispbyte's free plan stops it at about 15% average). Most of
Horaya's features cost almost nothing. The heavy parts are drawing the scrim wheel (about 0.25 seconds of CPU per
spin) and the explain feature (one Claude Code process per answer).

## Setup

1. **Clone the repository:**
   ```bash
   git clone https://github.com/Horali/Horaya-Bot.git
   cd Horaya-Bot
   ```

2. **Install dependencies** (Python 3.10+):
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables.** Copy `.env.example` to `.env`:
   ```env
   DISCORD_TOKEN=your_bot_token_here
   VOICE_CHANNEL_ID=your_voice_channel_id_here
   PORT=8000
   BOT_ROLE=main
   CHAT_CHANNEL_ID=your_chat_channel_id_here
   REMINDER_USER_ID=your_discord_user_id_here
   REMINDER_TEST=0
   ```
   For a voice-only backup bot, set `BOT_ROLE=backup` and leave out the `main`-only variables.

4. **Discord Developer Portal settings:**
   - Under your bot application → **Bot** → **Privileged Gateway Intents**, enable **Message Content Intent**
     (for `hora?`, `explain`, and quick moderation) and **Server Members Intent** (for quick moderation name lookup),
     both `main` role only.
   - Invite the bot with the `bot` scope. It includes slash commands, so `/scrim` shows up after the first start.

5. **Run the bot:**
   ```bash
   python bot.py
   ```

## Cloud deployment (Kerit Cloud, Wispbyte / Pterodactyl)

- Set **App py file** to `bot.py`.
- If using Git auto-update, point **Git Repo Address** to `https://github.com/Horali/Horaya-Bot`.
- Place your `.env` file in the server root via the panel File Manager.
- Make sure the assigned server port matches (the bot detects `SERVER_PORT` on its own).
- **Wispbyte auto update:** the main bot's startup command starts with a block that turns an uploaded folder into
  a git checkout in place (`git init`, fetch `main`, `reset --hard`). Files that are not in the repo, like `.env`
  and the state files, stay. After that, Auto Update runs `git pull` on every start, so **push, then Restart**.
  Wispbyte's own Clone button works only on an empty server, so do not use it.
