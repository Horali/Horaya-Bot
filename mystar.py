"""/mystar: the owner controls the "with my_star" Discord activity.

/mystar on, /mystar off, /mystar status <text> (empty = default line), /mystar show.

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
    group = app_commands.Group(name="mystar", description="The 'with my_star' activity on your profile")
    note = "" if SECRET else " (MYSTAR_SECRET is not set, so your PC can't see this yet)"

    async def owner_only(interaction: discord.Interaction) -> bool:
        if interaction.user.id != owner_id:
            await interaction.response.send_message("Sorry, i only serve rara", ephemeral=True)
            return False
        return True

    async def update(interaction: discord.Interaction, message: str, **changes) -> None:
        state = _load(state_file)
        state.update(changes)
        try:
            _save(state_file, state)
        except Exception:
            log.exception("Failed to save mystar state")
            await interaction.response.send_message("Couldn't save that. Try again.", ephemeral=True)
            return
        log.info("mystar changed: %s", ", ".join(changes))
        await interaction.response.send_message(f"{message} Your PC picks it up in about 15 seconds.{note}",
                                                ephemeral=True)

    @group.command(name="on", description="Show the card (run it again to re-send the card)")
    async def on(interaction: discord.Interaction):
        if await owner_only(interaction):
            await update(interaction, "my_star activity is now **on**.", on=True, rev=_load(state_file)["rev"] + 1)

    @group.command(name="off", description="Hide the card")
    async def off(interaction: discord.Interaction):
        if await owner_only(interaction):
            await update(interaction, "my_star activity is now **off**.", on=False)

    @group.command(name="status", description="Change the line under my_star's name (leave empty for the default)")
    @app_commands.describe(text=f"The new line, up to {STATUS_MAX} characters")
    async def status(interaction: discord.Interaction,
                     text: app_commands.Range[str, 2, STATUS_MAX] | None = None):  # Discord needs 2+ characters
        if not await owner_only(interaction):
            return
        text = (text or "").strip()
        message = f"Status is now: **{discord.utils.escape_markdown(text)}**" if text else "Status is back to the default."
        await update(interaction, message, status=text)

    @group.command(name="show", description="See if the card is on, and its status")
    async def show(interaction: discord.Interaction):
        if not await owner_only(interaction):
            return
        state = _load(state_file)
        status_text = discord.utils.escape_markdown(state["status"]) if state["status"] else "(default)"
        await interaction.response.send_message(
            f"my_star activity is **{'on' if state['on'] else 'off'}**. Status: {status_text}", ephemeral=True)

    tree.add_command(group)
