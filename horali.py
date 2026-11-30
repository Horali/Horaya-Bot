"""/horali: friends control the "with Horali" Discord activity on their own profile.

/horali [power:on|off] [status:<text>] [reset_status:True]. All optional; no options shows the state.
It works like /mystar, but the state is per user. Only IDs in HORALI_USERS (comma list) can use it.

The activity runs on the friend's PC (Horali.exe from the my-star-activity repo), because a bot cannot set a
user's activity. That program asks GET /horali/<user_id> every 15 seconds with the HORALI_KEY in the X-Horali-Key
header. The answer has the state and the card data (Horali's live profile). Horaya reads the profile with its own
bot token, so the .exe holds no real secret. HORALI_KEY is baked into the .exe: it only stops random scans.
Without HORALI_KEY the web link is off. The default state is off.
"""
import hmac
import json
import logging
import os
import threading
import time
import urllib.request

import discord
from discord import app_commands
from flask import Flask, jsonify, request

log = logging.getLogger("vcbot.horali")

HORALI_ID = 371275541862678528  # the profile on the card
KEY = os.environ.get("HORALI_KEY", "").strip()
USERS = {int(x) for x in os.environ.get("HORALI_USERS", "").replace(" ", "").split(",") if x.isdigit()}
DEFAULT_STATUS = os.environ.get("HORALI_DEFAULT_STATUS", "").strip()
STATUS_MAX = 128  # Discord's limit for the activity's state line
PROFILE_TTL = 10 * 60  # seconds
API = "https://discord.com/api/v10"


def _blank() -> dict:
    return {"on": False, "rev": 0, "status": "", "at": 0}


def _load_all(state_file: str) -> dict:
    """{"<user_id>": {"on", "rev", "status", "at"}}. Same fields as /mystar's state, one entry per friend."""
    try:
        with open(state_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("Failed to load horali state")
    return {}


def load(state_file: str, user_id: int) -> dict:
    raw = _load_all(state_file).get(str(user_id)) or {}
    state = _blank()
    try:
        state.update(on=bool(raw.get("on", False)), rev=int(raw.get("rev", 0)),
                     status=str(raw.get("status", "")), at=int(raw.get("at", 0)))
    except Exception:
        log.exception("Bad horali state for %s", user_id)
    return state


def save(state_file: str, user_id: int, state: dict) -> None:
    data = _load_all(state_file)
    data[str(user_id)] = state
    tmp_file = f"{state_file}.tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp_file, state_file)


def apply_power(state: dict, on: bool) -> None:
    state["on"] = on
    if on:
        state["rev"] += 1  # the PC sends the card again on every power on
    state["at"] = int(time.time() * 1000)


def avatar_url(user_id: int, avatar_hash: str | None) -> str:
    """Same rule as avatarUrl() in my-star-activity's index.js."""
    if not avatar_hash:
        return f"https://cdn.discordapp.com/embed/avatars/{(user_id >> 22) % 6}.png"
    ext = "gif" if avatar_hash.startswith("a_") else "png"  # "a_" = animated avatar
    return f"https://cdn.discordapp.com/avatars/{user_id}/{avatar_hash}.{ext}?size=512"


class ProfileCache:
    """Horali's profile, read with the bot token, kept for PROFILE_TTL. On an error it keeps the last good copy."""

    def __init__(self, token: str, fetch=None):
        self.token = token
        self.fetch = fetch or self._fetch
        self.lock = threading.Lock()
        self.profile = {"displayName": "miuveox", "username": "Horali", "avatar": avatar_url(HORALI_ID, None)}
        self.until = 0.0

    def _fetch(self) -> dict:
        req = urllib.request.Request(f"{API}/users/{HORALI_ID}", headers={
            "Authorization": f"Bot {self.token}",
            "User-Agent": "DiscordBot (horaya, 1.0)",
        })
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.load(r)

    def get(self) -> dict:
        with self.lock:
            if time.monotonic() < self.until:
                return self.profile
            self.until = time.monotonic() + PROFILE_TTL
            try:
                user = self.fetch()
                # The two names are swapped on purpose. Horali.exe puts "displayName" on the name line and
                # "username" in the button, and the card must read "miuveox" / "View Horali's profile".
                # A swap here changes the card without a new exe.
                self.profile = {
                    "displayName": user["username"],
                    "username": user.get("global_name") or user["username"],
                    "avatar": avatar_url(HORALI_ID, user.get("avatar")),
                }
            except Exception:
                log.exception("Could not read Horali's profile, keeping the last copy")
                self.until = time.monotonic() + 60  # try again sooner
            return self.profile


def register_web(app: Flask, state_file: str, token: str, profile: ProfileCache | None = None) -> None:
    """Add GET /horali/<user_id> to the keep-alive web server. Call before the server starts."""
    cache = profile or ProfileCache(token)

    @app.route("/horali/<int:user_id>", methods=["GET"])
    def horali_state(user_id: int):
        key = request.headers.get("X-Horali-Key", "")
        if not KEY or not hmac.compare_digest(key, KEY) or user_id not in USERS:
            return jsonify(error="not found"), 404
        state = load(state_file, user_id)
        return jsonify(on=state["on"], rev=state["rev"], status=state["status"] or DEFAULT_STATUS,
                       profile=cache.get())


def setup(tree: app_commands.CommandTree, state_file: str) -> None:
    """One /horali command, like /mystar. Each allowed user has their own state."""

    @tree.command(name="horali", description="Show, hide or change the 'with Horali' activity on your profile")
    @app_commands.describe(
        power="on shows the card (on again re-sends it), off hides it",
        status=f"New line under Horali's name, 2 to {STATUS_MAX} characters",
        reset_status="True puts the line back to the default",
    )
    @app_commands.choices(power=[app_commands.Choice(name="on", value="on"),
                                 app_commands.Choice(name="off", value="off")])
    async def horali(interaction: discord.Interaction,
                     power: app_commands.Choice[str] | None = None,
                     status: app_commands.Range[str, 2, STATUS_MAX] | None = None,
                     reset_status: bool | None = None):
        await interaction.response.send_message(
            run(state_file, interaction.user.id, power.value if power else None, status, reset_status),
            ephemeral=True)


def run(state_file: str, user_id: int, power: str | None, status: str | None, reset_status: bool | None) -> str:
    """The command's logic without Discord, so tests can call it. Returns the reply text."""
    if user_id not in USERS:
        return "Sorry, i only serve rara"
    state = load(state_file, user_id)
    changed = []
    if power is not None:
        apply_power(state, power == "on")
        changed.append(f"card **{power}**")
    if reset_status:
        state["status"] = ""
        changed.append("status back to the default")
    elif status is not None and status.strip():
        state["status"] = status.strip()[:STATUS_MAX]
        changed.append(f"status: **{discord.utils.escape_markdown(state['status'])}**")

    if not changed:
        status_text = discord.utils.escape_markdown(state["status"]) if state["status"] else "(default)"
        return f"Horali activity is **{'on' if state['on'] else 'off'}**. Status: {status_text}"
    try:
        save(state_file, user_id, state)
    except Exception:
        log.exception("Failed to save horali state")
        return "Couldn't save that. Try again."
    log.info("horali changed for %s: %s", user_id, "; ".join(changed))
    note = "" if KEY else " (HORALI_KEY is not set, so Horali.exe can't see this yet)"
    return f"Done: {', '.join(changed)}. Horali.exe picks it up in about 15 seconds.{note}"
