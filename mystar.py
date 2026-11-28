"""/mystar: the owner controls the "with my_star" Discord activity.

/mystar [power:on|off] [status:<text>] [reset_status:True]. All optional; no options shows the state.

POST /mystar {"on": bool} with the same key is the "set" call: the Activity Controller on the PC uses it, so its
switch and /mystar stay the same switch. "at" is the server time (epoch ms) of the last power change.

The activity itself runs on the owner's PC (the my-star-activity repo), because a bot cannot set a user's activity.
That program asks GET /mystar every 15 seconds, with the MYSTAR_SECRET key in the X-Mystar-Key header, and
shows, hides or updates the card. Without MYSTAR_SECRET the web link is off. The default state is off.
"""
import hmac
import json
import logging
import os
import time

import discord
from discord import app_commands
from flask import Flask, jsonify, request

log = logging.getLogger("vcbot.mystar")

SECRET = os.environ.get("MYSTAR_SECRET", "").strip()
STATUS_MAX = 128  # Discord's limit for the activity's state line


def _load(state_file: str) -> dict:
    """{"on": bool, "rev": int, "status": str, "at": int}. rev goes up on every power on, so the PC sends the card
    again. An empty status means the PC uses its own default line. at = epoch ms of the last power change (0 = never)."""
    try:
        with open(state_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {
            "on": bool(data.get("on", False)),
            "rev": int(data.get("rev", 0)),
            "status": str(data.get("status", "")),
            "at": int(data.get("at", 0)),
        }
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("Failed to load mystar state")
    return {"on": False, "rev": 0, "status": "", "at": 0}


def _save(state_file: str, state: dict) -> None:
    tmp_file = f"{state_file}.tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp_file, state_file)


def _apply_power(state: dict, on: bool) -> None:
    state["on"] = on
    if on:
        state["rev"] += 1
    state["at"] = int(time.time() * 1000)


def load(state_file: str) -> dict:
    return _load(state_file)


def set_power(state_file: str, on: bool) -> dict:
    """Turn the card on or off and save it. Returns the new state. Raises on a save error."""
    state = _load(state_file)
    _apply_power(state, bool(on))
    _save(state_file, state)
    log.info("mystar power set to %s", "on" if on else "off")
    return state


def register_web(app: Flask, state_file: str) -> None:
    """Add GET and POST /mystar to the keep-alive web server. Call before the server starts."""

    @app.route("/mystar", methods=["GET", "POST"])
    def mystar_state():
        key = request.headers.get("X-Mystar-Key", "")
        if not SECRET or not hmac.compare_digest(key, SECRET):
            return jsonify(error="not found"), 404
        if request.method == "GET":
            return jsonify(**_load(state_file))
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
            return jsonify(error="send {\"on\": true|false}"), 400
        try:
            return jsonify(**set_power(state_file, body["on"]))
        except Exception:
            log.exception("Failed to save mystar state")
            return jsonify(error="save failed"), 500


def setup(tree: app_commands.CommandTree, owner_id: int, state_file: str) -> None:
    """One /mystar command. Every option is optional, so any mix works. With no options it shows the state."""
    note = "" if SECRET else " (MYSTAR_SECRET is not set, so your PC can't see this yet)"

    @tree.command(name="mystar", description="Show, hide or change the 'with my_star' activity on your profile")
    @app_commands.describe(
        power="on shows the card (on again re-sends it), off hides it",
        status=f"New line under my_star's name, 2 to {STATUS_MAX} characters",
        reset_status="True puts the line back to the default",
    )
    @app_commands.choices(power=[app_commands.Choice(name="on", value="on"),
                                 app_commands.Choice(name="off", value="off")])
    async def mystar(interaction: discord.Interaction,
                     power: app_commands.Choice[str] | None = None,
                     status: app_commands.Range[str, 2, STATUS_MAX] | None = None,  # Discord needs 2+ characters
                     reset_status: bool | None = None):
        if interaction.user.id != owner_id:
            await interaction.response.send_message("Sorry, i only serve rara", ephemeral=True)
            return
        state = _load(state_file)
        changed = []
        if power is not None:
            _apply_power(state, power.value == "on")
            changed.append(f"card **{power.value}**")
        if reset_status:
            state["status"] = ""
            changed.append("status back to the default")
        elif status is not None and status.strip():
            state["status"] = status.strip()
            changed.append(f"status: **{discord.utils.escape_markdown(state['status'])}**")

        if not changed:
            status_text = discord.utils.escape_markdown(state["status"]) if state["status"] else "(default)"
            await interaction.response.send_message(
                f"my_star activity is **{'on' if state['on'] else 'off'}**. Status: {status_text}", ephemeral=True)
            return
        try:
            _save(state_file, state)
        except Exception:
            log.exception("Failed to save mystar state")
            await interaction.response.send_message("Couldn't save that. Try again.", ephemeral=True)
            return
        log.info("mystar changed: %s", "; ".join(changed))
        await interaction.response.send_message(
            f"Done: {', '.join(changed)}. Your PC picks it up in about 15 seconds.{note}", ephemeral=True)
