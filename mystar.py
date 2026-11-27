"""/mystar: the owner turns the "with my_star" Discord activity on or off.

The activity itself runs on the owner's PC (the MyStarActivity repo), because a bot cannot set a user's activity.
That program asks GET /mystar every few seconds, with the MYSTAR_SECRET key in the X-Mystar-Key header, and
shows or hides the card. Without MYSTAR_SECRET the web link is off. The default state is off.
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


def _load(state_file: str) -> dict:
    """{"on": bool, "rev": int}. rev goes up on every /mystar on, so the PC sends the card again."""
    try:
        with open(state_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {"on": bool(data.get("on", False)), "rev": int(data.get("rev", 0))}
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("Failed to load mystar state")
    return {"on": False, "rev": 0}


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
    @tree.command(name="mystar", description="Show or hide the 'with my_star' activity on your profile")
    @app_commands.describe(state="on or off (leave empty to see the current state)")
    @app_commands.choices(state=[app_commands.Choice(name="on", value="on"),
                                 app_commands.Choice(name="off", value="off")])
    async def mystar(interaction: discord.Interaction, state: app_commands.Choice[str] | None = None):
        if interaction.user.id != owner_id:
            await interaction.response.send_message("Sorry, i only serve rara", ephemeral=True)
            return
        if state is None:
            now = "on" if _load(state_file)["on"] else "off"
            await interaction.response.send_message(f"my_star activity is **{now}**.", ephemeral=True)
            return
        current = _load(state_file)
        on = state.value == "on"
        try:
            _save(state_file, {"on": on, "rev": current["rev"] + (1 if on else 0)})
        except Exception:
            log.exception("Failed to save mystar state")
            await interaction.response.send_message("Couldn't save that. Try again.", ephemeral=True)
            return
        log.info("mystar turned %s", state.value)
        extra = "" if SECRET else " (MYSTAR_SECRET is not set, so your PC can't see this yet)"
        await interaction.response.send_message(
            f"my_star activity is now **{state.value}**. Your PC picks it up in about 15 seconds. (Run `/mystar on` again to re-send the card.){extra}",
            ephemeral=True,
        )
