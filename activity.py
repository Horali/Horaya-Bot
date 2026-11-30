"""/activity: the owner sees and changes the Activity Controller list (DiscordActivityController repo) from the phone.

The controller runs on the owner's PC and picks which Discord activity card shows. Every 15 seconds it sends its
list to POST /activity/sync (ACTIVITY_SECRET in the X-Activity-Key header) and collects the changes that wait
here. So a change from /activity takes up to 15 seconds. Without ACTIVITY_SECRET the web link is off.

/activity [source:<name>] [power:on|off] [pin:1h|off] [move:top|up|down]. No options shows the list.
/activity window:open|close opens the controller window on the PC or sends it back to the tray (no source needed).
My Star power goes straight to the /mystar state (the same switch), so it works when the PC is off too.
"""
import hmac
import json
import logging
import os
import threading
import time

import discord
from discord import app_commands
from flask import Flask, jsonify, request

import mystar

log = logging.getLogger("vcbot.activity")

SECRET = os.environ.get("ACTIVITY_SECRET", "").strip()
OFFLINE_MS = 45_000  # 3 missed syncs
CHANGE_TTL_MS = 120_000  # a change the PC never collected is dropped
MAX_ROWS = 50
MAX_QUEUE = 20
STATUSES = {"showing", "ready", "offline", "off", "ownoff"}
STATUS_TEXT = {
    "showing": "shows now",
    "ready": "ready",
    "offline": "not running",
    "off": "off",
    "ownoff": "own switch off",
}
ACTIONS = {"power": {"on", "off"}, "pin": {"1h", "off"}, "move": {"top", "up", "down"},
           "window": {"open", "close"}}
APP_SOURCE = "_app"  # the source of a change for the controller itself, not for a row

_lock = threading.Lock()


def _now() -> int:
    return int(time.time() * 1000)


# --- state (pure helpers, tested) --------------------------------------------------------------------------------

def empty_state() -> dict:
    return {"list": None, "queue": [], "next_id": 1}


def load(state_file: str) -> dict:
    try:
        with open(state_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        state = empty_state()
        if isinstance(data.get("list"), dict):
            state["list"] = data["list"]
        if isinstance(data.get("queue"), list):
            state["queue"] = [c for c in data["queue"] if isinstance(c, dict)]
        state["next_id"] = int(data.get("next_id", 1))
        return state
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("Failed to load activity state")
    return empty_state()


def save(state_file: str, state: dict) -> None:
    tmp_file = f"{state_file}.tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp_file, state_file)


def is_online(state: dict, now: int) -> bool:
    lst = state.get("list")
    return bool(lst) and now - int(lst.get("seen_at", 0)) < OFFLINE_MS


def drop_old(state: dict, now: int) -> None:
    state["queue"] = [c for c in state["queue"] if now - int(c.get("at", 0)) < CHANGE_TTL_MS]


def queue_change(state: dict, source: str, action: str, value: str, now: int) -> dict:
    if action not in ACTIONS or value not in ACTIONS[action]:
        raise ValueError(f"bad change {action}:{value}")
    drop_old(state, now)
    change = {"id": state["next_id"], "source": source, "action": action, "value": value, "at": now}
    state["next_id"] += 1
    state["queue"] = (state["queue"] + [change])[-MAX_QUEUE:]
    return change


def take_changes(state: dict, now: int) -> list:
    drop_old(state, now)
    changes, state["queue"] = state["queue"], []
    return changes


def clean_list(body, now: int):
    """The list the controller sent, cleaned. None when the body is not a list payload."""
    if not isinstance(body, dict) or not isinstance(body.get("rows"), list):
        return None
    rows = []
    for r in body["rows"][:MAX_ROWS]:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not r["id"]:
            continue
        pinned = r.get("pinnedUntil")
        rows.append({
            "id": r["id"][:64],
            "name": str(r.get("name") or r["id"])[:64],
            "status": r.get("status") if r.get("status") in STATUSES else "offline",
            "enabled": r.get("enabled") is not False,
            "pinned_until": int(pinned) if isinstance(pinned, (int, float)) and not isinstance(pinned, bool) else None,
        })
    winner = body.get("winner")
    return {
        "rows": rows,
        "winner": winner[:64] if isinstance(winner, str) else None,
        "discord_open": body.get("discordOpen") is True,
        "seen_at": now,
    }


def find_source(state: dict, text: str):
    """Row id for a name or id typed by the owner, or None."""
    lst = state.get("list") or {}
    t = (text or "").strip().lower()
    for r in lst.get("rows", []):
        if t in (r["id"].lower(), r["name"].lower()):
            return r["id"]
    if t in ("mystar", "my star"):
        return "mystar"
    return None


def format_list(state: dict, now: int) -> str:
    lst = state.get("list")
    if not lst:
        return "The controller has not sent its list yet."
    lines = []
    for i, r in enumerate(lst["rows"], 1):
        status = STATUS_TEXT.get(r["status"], r["status"])
        pin = ""
        if r.get("pinned_until") and r["pinned_until"] > now:
            pin = f" · pinned until <t:{r['pinned_until'] // 1000}:t>"
        mark = "▶ " if r["status"] == "showing" else ""
        lines.append(f"`{i}.` {mark}**{discord.utils.escape_markdown(r['name'])}**: {status}{pin}")
    if not lines:
        lines.append("(no sources)")
    if not lst.get("discord_open"):
        lines.append("Discord is closed on the PC.")
    else:
        showing = next((r for r in lst["rows"] if r["status"] == "showing"), None)
        lines.append(f"On your profile: **{discord.utils.escape_markdown(showing['name'])}**" if showing
                     else "On your profile: nothing")
    lines.append(f"List from <t:{lst['seen_at'] // 1000}:R>.")
    return "\n".join(lines)


# --- web --------------------------------------------------------------------------------------------------------

def register_web(app: Flask, state_file: str, mystar_file: str) -> None:
    """Add POST /activity/sync to the keep-alive web server. Call before the server starts."""

    @app.route("/activity/sync", methods=["POST"])
    def activity_sync():
        key = request.headers.get("X-Activity-Key", "")
        if not SECRET or not hmac.compare_digest(key, SECRET):
            return jsonify(error="not found"), 404
        if (request.content_length or 0) > 64_000:
            return jsonify(error="too large"), 413
        now = _now()
        lst = clean_list(request.get_json(silent=True), now)
        if lst is None:
            return jsonify(error="send {rows: [...]}"), 400
        with _lock:
            state = load(state_file)
            state["list"] = lst
            changes = take_changes(state, now)
            try:
                save(state_file, state)
            except Exception:
                log.exception("Failed to save activity state")
                return jsonify(error="save failed"), 500
        ms = mystar.load(mystar_file)
        if changes:
            log.info("activity: sent %d change(s) to the controller", len(changes))
        return jsonify(changes=changes, mystar={"on": ms["on"], "at": ms["at"]})


# --- the command ------------------------------------------------------------------------------------------------

def setup(tree: app_commands.CommandTree, owner_id: int, state_file: str, mystar_file: str) -> None:

    @tree.command(name="activity", description="Show or change which activity card your PC shows")
    @app_commands.describe(
        source="The row to change (from the controller list)",
        power="on lets the source show, off stops it",
        pin="1h makes the source win for 1 hour, off removes the pin",
        move="Move the row in the priority list",
        window="open shows the controller window on the PC, close sends it back to the tray",
    )
    @app_commands.choices(
        power=[app_commands.Choice(name="on", value="on"), app_commands.Choice(name="off", value="off")],
        pin=[app_commands.Choice(name="1h", value="1h"), app_commands.Choice(name="off", value="off")],
        move=[app_commands.Choice(name="top", value="top"), app_commands.Choice(name="up", value="up"),
              app_commands.Choice(name="down", value="down")],
        window=[app_commands.Choice(name="open", value="open"), app_commands.Choice(name="close", value="close")],
    )
    async def activity(interaction: discord.Interaction,
                       source: str | None = None,
                       power: app_commands.Choice[str] | None = None,
                       pin: app_commands.Choice[str] | None = None,
                       move: app_commands.Choice[str] | None = None,
                       window: app_commands.Choice[str] | None = None):
        if interaction.user.id != owner_id:
            await interaction.response.send_message("Sorry, i only serve rara", ephemeral=True)
            return
        if not SECRET:
            await interaction.response.send_message(
                "The controller link is off (ACTIVITY_SECRET is not set on the bot).", ephemeral=True)
            return
        await interaction.response.send_message(_run(state_file, mystar_file, source, power, pin, move, window),
                                                ephemeral=True)

    @activity.autocomplete("source")
    async def source_autocomplete(interaction: discord.Interaction, current: str):
        rows = (load(state_file).get("list") or {}).get("rows", [])
        cur = current.strip().lower()
        return [app_commands.Choice(name=r["name"][:100], value=r["id"])
                for r in rows if cur in r["name"].lower() or cur in r["id"].lower()][:25]


def _queue(state_file: str, changes: list, now: int) -> bool:
    """Queue (source, action, value) changes. False when the save failed."""
    with _lock:
        state = load(state_file)
        for sid, action, value in changes:
            queue_change(state, sid, action, value, now)
        try:
            save(state_file, state)
        except Exception:
            log.exception("Failed to save activity state")
            return False
    return True


def _run_window(state_file: str, value: str, now: int) -> str:
    with _lock:
        state = load(state_file)
    if not is_online(state, now):
        return "**The controller is offline**, so I can't reach the window. Start it on the PC."
    if not _queue(state_file, [(APP_SOURCE, "window", value)], now):
        return "Couldn't save that. Try again."
    log.info("activity: queued window %s", value)
    if value == "open":
        return "The controller window opens on your PC in about 15 seconds."
    return "The controller window goes back to the tray in about 15 seconds. The cards keep working."


def _run(state_file: str, mystar_file: str, source, power, pin, move, window=None) -> str:
    wanted = [(a, c.value) for a, c in (("power", power), ("pin", pin), ("move", move)) if c is not None]
    now = _now()
    if window is not None:
        out = _run_window(state_file, window.value, now)
        if not wanted:
            return out
        return out + "\n" + _run(state_file, mystar_file, source, power, pin, move)
    with _lock:
        state = load(state_file)
    if not wanted:
        head = "" if is_online(state, now) else "**The controller is offline.** Last list:\n"
        return head + format_list(state, now)
    if not source:
        return "Pick a `source` too."
    sid = find_source(state, source)
    if sid is None:
        return f"I don't know the source `{discord.utils.escape_markdown(source)}`.\n" + format_list(state, now)

    done = []
    if sid == "mystar" and power is not None:
        try:
            mystar.set_power(mystar_file, power.value == "on")
        except Exception:
            log.exception("Failed to save mystar state")
            return "Couldn't save that. Try again."
        done.append(f"My Star **{power.value}**")
        wanted = [w for w in wanted if w[0] != "power"]

    online = is_online(state, now)
    if wanted and not online:
        head = f"Done: {', '.join(done)}.\n" if done else ""
        return head + "**The controller is offline.** Nothing else changed. Last list:\n" + format_list(state, now)
    if wanted:
        if not _queue(state_file, [(sid, a, v) for a, v in wanted], now):
            return "Couldn't save that. Try again."
        done += [f"{a} **{v}**" for a, v in wanted]
        log.info("activity: queued %s for %s", wanted, sid)
    tail = "Your PC applies it in about 15 seconds." if online else "Your PC picks it up when it is back."
    return f"Done: {', '.join(done)}. {tail}\n" + format_list(state, now)
