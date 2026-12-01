Status: active
Needs user: no
Updated: 2026-12-01 18:51
Agent: T3 Code, Antigravity (Orchestrator Neon), adbed2d7-5529-4ab8-b322-df5ecf7aaa3a

## Goal and why

Finish deploying plain-text quick moderation (`horaya timeout` / `mute` / `untimeout` / `unmute`) so Horaya runs the new code live on Wispbyte.

## Current state

Code, 34 passing tests (`python -m pytest -q tests`), and docs are committed and pushed to `main` (`9281709`, `6e7ceef`, `a0e6bed`).
Both `~/.gemini/config/mcp_config.json` and T3 Code's Antigravity `mcp_config.json` now configure `chrome-devtools` (`npx.cmd -y chrome-devtools-mcp@latest --autoConnect`), and Queen Hora enabled Remote debugging in Chrome.
Discord Developer Portal intent toggle and Wispbyte restart have not run yet.

## Next steps

1. Connect to Queen Hora's logged-in Chrome via the `chrome-devtools` MCP server (she will click **Allow** on Chrome's prompt if shown).
2. Open `https://discord.com/developers/applications`, open **Horaya** (NOT **Horaya 2**), go to **Bot** -> **Privileged Gateway Intents**, confirm **Message Content Intent** is ON, turn ON **Server Members Intent**, click **Save Changes**, and verify it stays ON.
3. Only after **Server Members Intent** is saved ON, open `https://wispbyte.com/client`, open **`horaya-backup`** (the main bot), and click **Restart**.
4. Watch Wispbyte console logs until Auto Update pulls `main` and Horaya prints `Logged in as ... (role: main)` with no `PrivilegedIntentsRequired` error or Python traceback.
5. Finish the handoff: remove this task's line from `HANDOFF.md`, delete `handoffs/quick-moderation.md`, commit (`docs(handoff): close quick moderation task`), and push to `main`.

## Open problems

None. Do not restart Wispbyte before saving **Server Members Intent**, or Discord will reject `intents.members`. If either site asks for a CAPTCHA, password, or 2FA, stop and ask Queen Hora.

## Decisions and lessons

- Allowed callers: `OWNER_IDS` (`OWNER_ID` and Lumi); others get `"Sorry, i only serve rara"`.
- Actions: `timeout`/`mute` (duration + optional reason, or reply shortcut) and `untimeout`/`unmute` (no duration needed, optional reason, or reply shortcut).
- Matching searches `nick`, `global_name`, and `name` with Unicode normalization; unique best tier runs immediately, ties and close typos show 1-click owner-only buttons.
- Backup bot (`BOT_ROLE=backup`) does not enable `intents.members`.

## Where to look

- `moderation.py`, `bot.py`, `tests/test_moderation.py`, `README.md`, `HANDOFF.md`.
