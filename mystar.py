"""/mystar: the owner controls the "with my_star" Discord activity.

/mystar [power:on|off] [status:<text>] [reset_status:True]. All optional; no options shows the state.

The activity itself runs on the owner's PC (the my-star-activity repo), because a bot cannot set a user's activity.
That program asks GET /mystar every 15 seconds, with the MYSTAR_SECRET key in the X-Mystar-Key header, and
shows, hides or updates the card. Without MYSTAR_SECRET the web link is off. The default state is off.
"""
import hmac
import json
import logging
import os

import discord
from discord import app_commands
from flask import Flask, jsonify, request

log = logging.getLogger("vcbot.mystar")

SECRET = os.environ.get("MYSTAR_SECRET", "").strip()
STATUS_MAX = 128  # Discord's limit for the activity's state line


def _load(state_file: str) -> dict:
    """{"on": bool, "rev": int, "status": str}. rev goes up on every /mystar on, so the PC sends the card again.
    An empty status means the PC uses its own default line."""
    try:
        with open(state_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {
            "on": bool(data.get("on", False)),
            "rev": int(data.get("rev", 0)),
            "status": str(data.get("status", "")),
        }
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("Failed to load mystar state")
    return {"on": False, "rev": 0, "status": ""}


def _save(state_file: str, state: dict) -> None:
    tmp_file = f"{state_file}.tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp_file, state_file)


def register_web(app: Flask, state_file: str) -> None:
    """Add GET /mystar to the keep-alive web server. Call before the server starts."""

    @app.route("/mystar")
    def mystar_state():
        key = request.headers.get("X-Mystar-Key", "")
        if not SECRET or not hmac.compare_digest(key, SECRET):
            return jsonify(error="not found"), 404
        return jsonify(**_load(state_file))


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
            state["on"] = power.value == "on"
            if state["on"]:
                state["rev"] += 1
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
