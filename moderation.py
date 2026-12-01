"""Plain-text quick moderation ("horaya timeout", "horaya untimeout", "mute", "unmute").

Matches any of a member's three Discord names (server nickname, global profile name, username)
with Unicode normalization and partial/substring matching, plus 1-click tie/typo confirmation buttons.
Only members in OWNER_IDS may use it; anyone else gets "Sorry, i only serve rara".
"""

from __future__ import annotations

import datetime
import difflib
import logging
import re
import unicodedata
from dataclasses import dataclass

import discord

log = logging.getLogger("vcbot.moderation")

NO = "Sorry, i only serve rara"
MAX_TIMEOUT = datetime.timedelta(days=28)
# Leave a small buffer below Discord's strict 28-day ceiling to avoid 400 errors from clock skew.
API_MAX_TIMEOUT = MAX_TIMEOUT - datetime.timedelta(seconds=10)
MAX_TIMEDELTA_SECONDS = 86400 * 10000

UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
DURATION_TOKEN_RE = re.compile(r"^(?:\d+[smhdw])+$", re.IGNORECASE)
DURATION_PART_RE = re.compile(r"(\d+)([smhdw])", re.IGNORECASE)
MENTION_OR_ID_RE = re.compile(r"^(?:<@!?(\d{15,22})>|(\d{15,22}))$")
ACTIONS = {"timeout": "timeout", "mute": "timeout", "untimeout": "untimeout", "unmute": "untimeout"}
WORD_SPLIT_RE = re.compile(r"[\s_\-.|/:]+")


@dataclass
class TimeoutParsed:
    target_member: object | None = None
    target_query: str | None = None
    duration: datetime.timedelta | None = None
    reason: str | None = None
    error: str | None = None


@dataclass
class UntimeoutResolved:
    mode: str  # "direct" | "exact" | "fuzzy" | "none" | "error"
    candidates: list
    reason_query: str | None = None
    reason: str | None = None
    error: str | None = None


def parse_trigger(content: str, bot_id: int | None = None) -> tuple[str, str] | None:
    """Parse a leading 'horaya <action> ...' or '@Horaya <action> ...' trigger."""
    text = content.strip()
    prefix = rf"(?:horaya|<@!?{bot_id}>)" if bot_id is not None else r"horaya"
    match = re.match(
        rf"^{prefix}[,:]?\s+(timeout|mute|untimeout|unmute)(?:\s+(.*))?$",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if match is None:
        return None
    action = ACTIONS[match.group(1).lower()]
    rest = (match.group(2) or "").strip()
    return action, rest


def is_duration_token(token: str) -> bool:
    """Return True if a whitespace-delimited token looks like a duration such as 10m or 1h30m."""
    return bool(DURATION_TOKEN_RE.fullmatch(token))


def parse_duration_tokens(tokens: list[str], start: int) -> tuple[datetime.timedelta, int]:
    """Parse one or more consecutive duration tokens starting at index `start`.

    Adjacent duration tokens are merged only while their units do not repeat, so
    `1h 30m` becomes 1h30m while `5m 10m late` keeps `10m late` as the reason.
    """
    total_seconds = 0
    seen_units: set[str] = set()
    idx = start
    while idx < len(tokens) and is_duration_token(tokens[idx]):
        parts = DURATION_PART_RE.findall(tokens[idx])
        units = {unit.lower() for _, unit in parts}
        if idx > start and (units & seen_units):
            break
        for amount, unit in parts:
            unit_lower = unit.lower()
            total_seconds += int(amount) * UNIT_SECONDS[unit_lower]
            seen_units.add(unit_lower)
        idx += 1
    capped = min(total_seconds, MAX_TIMEDELTA_SECONDS)
    return datetime.timedelta(seconds=capped), idx


def format_duration(td: datetime.timedelta) -> str:
    """Format a timedelta into a compact string like '1h 30m' or '2d'."""
    total = int(td.total_seconds())
    if total <= 0:
        return "0s"
    parts: list[str] = []
    for unit, sec in (("w", 604800), ("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        val, total = divmod(total, sec)
        if val:
            parts.append(f"{val}{unit}")
    return " ".join(parts)


def normalize_name(text: str) -> str:
    """Normalize fancy Unicode fonts, accents, case, and repeated whitespace."""
    norm = unicodedata.normalize("NFKC", text)
    norm = unicodedata.normalize("NFKD", norm)
    stripped = "".join(ch for ch in norm if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.casefold().split())


def compact_name(text: str) -> str:
    """Strip non-alphanumeric characters from a normalized name."""
    return "".join(ch for ch in normalize_name(text) if ch.isalnum())


def member_names(member) -> list[tuple[int, str]]:
    """Return non-empty (priority, raw_name) pairs across nick, global_name, and username."""
    names: list[tuple[int, str]] = []
    for priority, attr in ((0, "nick"), (1, "global_name"), (2, "name")):
        val = getattr(member, attr, None)
        if val:
            names.append((priority, val))
    return names


def score_name(qn: str, qc: str, raw_name: str) -> tuple[int, int, int] | None:
    """Score a normalized query against one member name across tiers 1 (exact) to 4 (substring)."""
    cn = normalize_name(raw_name)
    cc = compact_name(raw_name)
    if not cn:
        return None
    if qn == cn:
        return (1, 0, 0)
    if qc and qc == cc:
        return (1, 1, 0)
    if cn.startswith(qn):
        return (2, 0, abs(len(cn) - len(qn)))
    if qc and cc.startswith(qc):
        return (2, 1, abs(len(cc) - len(qc)))
    if any(word.startswith(qn) for word in WORD_SPLIT_RE.split(cn) if word):
        return (3, 0, abs(len(cn) - len(qn)))
    if qn in cn:
        return (4, 0, abs(len(cn) - len(qn)))
    if qc and len(qc) >= 2 and qc in cc:
        return (4, 1, abs(len(cc) - len(qc)))
    return None


def typo_score(qc: str, raw_name: str) -> float:
    """Return the best SequenceMatcher ratio between `qc` and words/prefixes of `raw_name`."""
    if len(qc) < 3:
        return 0.0
    cn = normalize_name(raw_name)
    cc = compact_name(raw_name)
    if not cc:
        return 0.0
    candidates = [cc]
    for word in WORD_SPLIT_RE.split(cn):
        wc = compact_name(word)
        if wc:
            candidates.append(wc)
    if len(cc) >= len(qc):
        candidates.append(cc[: len(qc)])
    return max(difflib.SequenceMatcher(None, qc, cand).ratio() for cand in candidates)


def _narrow_candidates(items: list, get_member, bot_id: int | None, prefer_timed_out: bool) -> list:
    """Drop the bot itself when others match, and prefer currently timed-out members if requested."""
    if bot_id is not None and len(items) > 1:
        non_bot = [item for item in items if get_member(item).id != bot_id]
        if non_bot:
            items = non_bot
    if prefer_timed_out:
        timed_out = [item for item in items if get_member(item).is_timed_out()]
        if timed_out:
            items = timed_out
    return items


def _display_lower(member) -> str:
    return (getattr(member, "display_name", None) or member.name).casefold()


def match_members(
    query: str,
    members,
    *,
    bot_id: int | None = None,
    prefer_timed_out: bool = False,
    allow_fuzzy: bool = True,
) -> tuple[str, list]:
    """Match a member query against all guild members' three Discord names.

    Returns (mode, matched_members) where mode is 'exact' (tiers 0-4), 'fuzzy', or 'none'.
    """
    mention_match = MENTION_OR_ID_RE.fullmatch(query.strip())
    if mention_match:
        target_id = int(mention_match.group(1) or mention_match.group(2))
        for member in members:
            if member.id == target_id:
                return "exact", [member]
        return "none", []

    qn = normalize_name(query)
    qc = compact_name(query)
    if not qn:
        return "none", []

    scored: list[tuple[tuple[int, int, int, int], object]] = []
    for member in members:
        best_key: tuple[int, int, int, int] | None = None
        for name_priority, raw_name in member_names(member):
            s = score_name(qn, qc, raw_name)
            if s is None:
                continue
            key = (s[0], s[1], s[2], name_priority)
            if best_key is None or key < best_key:
                best_key = key
        if best_key is not None:
            scored.append((best_key, member))

    if scored:
        scored = _narrow_candidates(scored, lambda item: item[1], bot_id, prefer_timed_out)
        best_tier = min(key[0] for key, _ in scored)
        winners = [(key, member) for key, member in scored if key[0] == best_tier]
        winners.sort(key=lambda item: (item[0][1], item[0][2], item[0][3], _display_lower(item[1])))
        return "exact", [member for _, member in winners]

    if allow_fuzzy and len(qc) >= 3:
        fuzzy: list[tuple[float, object]] = []
        for member in members:
            best_ratio = max((typo_score(qc, raw) for _, raw in member_names(member)), default=0.0)
            if best_ratio >= 0.75:
                fuzzy.append((best_ratio, member))
        if fuzzy:
            fuzzy = _narrow_candidates(fuzzy, lambda item: item[1], bot_id, prefer_timed_out)
            fuzzy.sort(key=lambda item: (-item[0], _display_lower(item[1])))
            return "fuzzy", [member for _, member in fuzzy[:5]]

    return "none", []


def parse_timeout_args(rest: str, replied_member) -> TimeoutParsed:
    """Parse target, duration, and optional reason for a timeout/mute command."""
    tokens = rest.split()
    if not tokens:
        return TimeoutParsed(
            error=(
                "Tell me who to time out and for how long, like `horaya timeout jordan 10m` "
                "(or reply to their message with `horaya timeout 10m`)."
            )
        )

    if is_duration_token(tokens[0]):
        if replied_member is not None:
            duration, next_idx = parse_duration_tokens(tokens, 0)
            reason = " ".join(tokens[next_idx:]).strip() or None
            return TimeoutParsed(target_member=replied_member, duration=duration, reason=reason)
        later_dur = next((i for i in range(1, len(tokens)) if is_duration_token(tokens[i])), None)
        if later_dur is None:
            return TimeoutParsed(
                error="Reply to a message or include a member name, like `horaya timeout jordan 10m`."
            )
        dur_idx = later_dur
    else:
        dur_idx = next((i for i in range(1, len(tokens)) if is_duration_token(tokens[i])), None)
        if dur_idx is None:
            return TimeoutParsed(
                error=(
                    "Give a duration like `30s`, `10m`, `1h30m`, `2d`, or `1w` "
                    "(for example: `horaya timeout jordan 10m`)."
                )
            )

    target_query = " ".join(tokens[:dur_idx])
    duration, next_idx = parse_duration_tokens(tokens, dur_idx)
    reason = " ".join(tokens[next_idx:]).strip() or None
    return TimeoutParsed(target_query=target_query, duration=duration, reason=reason)


def resolve_untimeout_args(
    rest: str,
    members,
    replied_member,
    *,
    bot_id: int | None = None,
) -> UntimeoutResolved:
    """Resolve target and optional reason for an untimeout/unmute command."""
    tokens = rest.split()
    if not tokens:
        if replied_member is not None:
            return UntimeoutResolved(mode="direct", candidates=[replied_member])
        return UntimeoutResolved(
            mode="error",
            candidates=[],
            error="Tell me who to untimeout, like `horaya untimeout jordan` (or reply to their message).",
        )

    if replied_member is not None and replied_member.is_timed_out():
        timed_out_pool = [m for m in members if m.is_timed_out()]
        for k in range(len(tokens), 0, -1):
            prefix = " ".join(tokens[:k])
            if k == 1 and MENTION_OR_ID_RE.fullmatch(prefix):
                mode, cands = match_members(prefix, members, bot_id=bot_id, allow_fuzzy=False)
            else:
                mode, cands = match_members(
                    prefix, timed_out_pool, bot_id=bot_id, prefer_timed_out=True, allow_fuzzy=False
                )
            if mode == "exact":
                reason = " ".join(tokens[k:]).strip() or None
                return UntimeoutResolved(mode="exact", candidates=cands, reason_query=prefix, reason=reason)
        return UntimeoutResolved(mode="direct", candidates=[replied_member], reason=rest.strip())

    for k in range(len(tokens), 0, -1):
        prefix = " ".join(tokens[:k])
        mode, cands = match_members(
            prefix, members, bot_id=bot_id, prefer_timed_out=True, allow_fuzzy=False
        )
        if mode == "exact":
            reason = " ".join(tokens[k:]).strip() or None
            return UntimeoutResolved(mode="exact", candidates=cands, reason_query=prefix, reason=reason)

    if replied_member is not None:
        return UntimeoutResolved(mode="direct", candidates=[replied_member], reason=rest.strip())

    for k in range(len(tokens), 0, -1):
        prefix = " ".join(tokens[:k])
        mode, cands = match_members(
            prefix, members, bot_id=bot_id, prefer_timed_out=True, allow_fuzzy=True
        )
        if mode == "fuzzy":
            reason = " ".join(tokens[k:]).strip() or None
            return UntimeoutResolved(mode="fuzzy", candidates=cands, reason_query=prefix, reason=reason)

    return UntimeoutResolved(mode="none", candidates=[], reason_query=rest.strip())


def member_tag(member) -> str:
    """Format a member mention paired with their username."""
    return f"<@{member.id}> ({member.name})"


def check_can_moderate(guild, member, action: str) -> str | None:
    """Return a plain-English error if Discord forbids this action, or None when allowed."""
    me = guild.me
    if me is not None and member.id == me.id:
        return "I'm not timed out." if action == "untimeout" else "I can't time out myself."
    if me is not None and not (me.guild_permissions.moderate_members or me.guild_permissions.administrator):
        return "I need the Moderate Members (or Administrator) permission to do that."
    if member.id == guild.owner_id:
        return "Discord won't let me moderate the server owner."
    if member.guild_permissions.administrator:
        return f"Discord won't let me moderate {member_tag(member)} because they have Admin permission."
    if me is not None and member.top_role >= me.top_role:
        return (
            f"I can't moderate {member_tag(member)} because their highest role is at or above mine. "
            "Move my role higher in Server Settings -> Roles."
        )
    return None


async def apply_action(
    guild,
    actor,
    member,
    action: str,
    duration: datetime.timedelta | None,
    reason: str | None,
) -> str:
    """Execute timeout or untimeout on `member` and return the status reply text."""
    blocked = check_can_moderate(guild, member, action)
    if blocked is not None:
        return blocked

    audit_reason = f"By {actor.name} ({actor.id}): {reason}" if reason else f"By {actor.name} ({actor.id})"
    audit_reason = audit_reason[:512]
    reason_line = f"\nReason: {reason}" if reason else ""

    try:
        if action == "timeout":
            assert duration is not None
            api_delta = min(duration, API_MAX_TIMEOUT)
            until = discord.utils.utcnow() + api_delta
            await member.timeout(until, reason=audit_reason)
            return (
                f"Timed out {member_tag(member)} for **{format_duration(duration)}** "
                f"(ends <t:{int(until.timestamp())}:R>).{reason_line}"
            )
        if not member.is_timed_out():
            return f"{member_tag(member)} isn't timed out right now."
        await member.timeout(None, reason=audit_reason)
        return f"Removed timeout from {member_tag(member)}.{reason_line}"
    except discord.Forbidden:
        return (
            f"Discord denied permission to moderate {member_tag(member)}. "
            "Make sure my role is above theirs and I have Moderate Members permission."
        )
    except discord.HTTPException as exc:
        log.exception("Discord HTTP error running %s on %s", action, member.id)
        return f"Discord rejected the {action} request ({exc.status})."


def _button_label(member) -> str:
    display = getattr(member, "display_name", None) or member.name
    if display.casefold() != member.name.casefold():
        return f"{display} (@{member.name})"[:80]
    return f"@{member.name}"[:80]


class ModerationPickView(discord.ui.View):
    """Owner-only 1-click picker shown when multiple members tie or a typo is suggested."""

    def __init__(
        self,
        owner_ids: set[int],
        guild,
        action: str,
        duration: datetime.timedelta | None,
        reason: str | None,
        candidates: list,
    ):
        super().__init__(timeout=60)
        self.owner_ids = owner_ids
        self.guild = guild
        self.action = action
        self.duration = duration
        self.reason = reason
        self.done = False
        self.message: discord.Message | None = None

        style = discord.ButtonStyle.danger if action == "timeout" else discord.ButtonStyle.success
        for candidate in candidates[:5]:
            btn = discord.ui.Button(label=_button_label(candidate), style=style)
            btn.callback = self._make_pick_callback(candidate)
            self.add_item(btn)

        cancel_btn = discord.ui.Button(label="Cancel", style=discord.ButtonStyle.secondary)
        cancel_btn.callback = self._cancel_callback
        self.add_item(cancel_btn)

    def _make_pick_callback(self, candidate):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id not in self.owner_ids:
                await interaction.response.send_message(NO, ephemeral=True)
                return
            if self.done:
                return
            self.done = True
            self.stop()
            result = await apply_action(
                self.guild, interaction.user, candidate, self.action, self.duration, self.reason
            )
            await interaction.response.edit_message(
                content=result, view=None, allowed_mentions=discord.AllowedMentions.none()
            )

        return callback

    async def _cancel_callback(self, interaction: discord.Interaction):
        if interaction.user.id not in self.owner_ids:
            await interaction.response.send_message(NO, ephemeral=True)
            return
        if self.done:
            return
        self.done = True
        self.stop()
        await interaction.response.edit_message(content="Cancelled.", view=None)

    async def on_timeout(self):
        if self.done or self.message is None:
            return
        for item in self.children:
            item.disabled = True
        try:
            await self.message.edit(view=self)
        except discord.HTTPException:
            pass


async def _resolve_reply_target(client, message: discord.Message) -> tuple[object | None, bool]:
    """Return (replied_member, replied_left) for a message that may reply to another."""
    if message.reference is None or message.reference.message_id is None:
        return None, False
    ref_msg = await client.replied_to(message)
    if ref_msg is None:
        return None, False
    member = message.guild.get_member(ref_msg.author.id)
    if member is not None:
        return member, False
    if isinstance(ref_msg.author, discord.Member):
        return ref_msg.author, False
    return None, True


async def _reply(message: discord.Message, content: str, view: discord.ui.View | None = None) -> discord.Message:
    kwargs = {"allowed_mentions": discord.AllowedMentions.none()}
    if view is not None:
        kwargs["view"] = view
    return await message.reply(content, **kwargs)


async def handle_message(client, message: discord.Message, owner_ids: set[int]) -> bool:
    """Handle a plain-text moderation command if present. Return True if handled."""
    if message.guild is None or message.author.bot:
        return False

    bot_id = client.user.id if client.user else None
    parsed = parse_trigger(message.content, bot_id)
    if parsed is None:
        return False

    action, rest = parsed
    if message.author.id not in owner_ids:
        await _reply(message, NO)
        return True

    if not message.guild.chunked:
        try:
            await message.guild.chunk(cache=True)
        except discord.DiscordException:
            log.warning("Could not chunk guild %s before moderation lookup", message.guild.id)

    replied_member, replied_left = await _resolve_reply_target(client, message)

    if action == "timeout":
        tokens = rest.split()
        if replied_left and (
            not tokens or (is_duration_token(tokens[0]) and not any(is_duration_token(t) for t in tokens[1:]))
        ):
            await _reply(message, "That user is no longer in this server.")
            return True

        parsed_args = parse_timeout_args(rest, replied_member)
        if parsed_args.error:
            await _reply(message, parsed_args.error)
            return True
        assert parsed_args.duration is not None
        if parsed_args.duration.total_seconds() <= 0:
            await _reply(message, "The timeout duration must be greater than 0 seconds.")
            return True
        if parsed_args.duration > MAX_TIMEOUT:
            await _reply(message, "Discord caps timeouts at 28 days (4w).")
            return True

        duration = parsed_args.duration
        reason = parsed_args.reason
        if parsed_args.target_member is not None:
            mode, candidates, query = "exact", [parsed_args.target_member], None
        else:
            query = parsed_args.target_query
            assert query is not None
            mode, candidates = match_members(
                query, message.guild.members, bot_id=bot_id, prefer_timed_out=False, allow_fuzzy=True
            )
    else:
        resolved = resolve_untimeout_args(rest, message.guild.members, replied_member, bot_id=bot_id)
        if replied_left and resolved.mode in ("error", "none"):
            await _reply(message, "That user is no longer in this server.")
            return True
        if resolved.mode == "error":
            assert resolved.error is not None
            await _reply(message, resolved.error)
            return True
        mode = "exact" if resolved.mode == "direct" else resolved.mode
        candidates = resolved.candidates
        query = resolved.reason_query
        reason = resolved.reason
        duration = None

    if mode == "none" or not candidates:
        await _reply(message, f"Couldn't find anyone matching `{query}`.")
        return True

    if mode == "exact" and len(candidates) == 1:
        result = await apply_action(message.guild, message.author, candidates[0], action, duration, reason)
        await _reply(message, result)
        return True

    if mode == "exact":
        label = "time out" if action == "timeout" else "untimeout"
        prompt = f"Multiple members match `{query}` — pick who to {label}:"
    else:
        desc = f"time out for **{format_duration(duration)}**" if action == "timeout" else "remove the timeout from"
        prompt = f"No exact match for `{query}` — did you mean one of these to {desc}?"

    view = ModerationPickView(owner_ids, message.guild, action, duration, reason, candidates)
    view.message = await _reply(message, prompt, view=view)
    return True
