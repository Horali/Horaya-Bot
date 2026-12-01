import asyncio
import datetime
from types import SimpleNamespace

import discord

import moderation

OWNER = 371275541862678528
LUMI = 259945602018705408
STRANGER = 999999999999999999
BOT_ID = 111111111111111111
OWNER_IDS = {OWNER, LUMI}


class FakePerms:
    def __init__(self, *, moderate_members=False, administrator=False):
        self.moderate_members = moderate_members
        self.administrator = administrator


class FakeMember:
    def __init__(
        self,
        uid: int,
        name: str,
        *,
        global_name: str | None = None,
        nick: str | None = None,
        top_role: int = 1,
        admin: bool = False,
        moderate: bool = False,
        timed_out: bool = False,
        bot: bool = False,
    ):
        self.id = uid
        self.name = name
        self.global_name = global_name
        self.nick = nick
        self.top_role = top_role
        self.guild_permissions = FakePerms(moderate_members=moderate or admin, administrator=admin)
        self._timed_out = timed_out
        self.bot = bot
        self.timeout_calls: list[tuple[object, str | None]] = []

    @property
    def display_name(self) -> str:
        return self.nick or self.global_name or self.name

    def is_timed_out(self) -> bool:
        return self._timed_out

    async def timeout(self, until, *, reason: str | None = None) -> None:
        self.timeout_calls.append((until, reason))
        self._timed_out = until is not None


class FakeGuild:
    def __init__(self, members: list[FakeMember], *, owner_id: int = OWNER, bot_role: int = 50, chunked: bool = True):
        self.id = 42
        self.members = members
        self.owner_id = owner_id
        self.chunked = chunked
        self.chunk_calls = 0
        self.me = next((m for m in members if m.id == BOT_ID), None)
        if self.me is None:
            self.me = FakeMember(BOT_ID, "Horaya", top_role=bot_role, admin=True, bot=True)

    def get_member(self, uid: int):
        return next((m for m in self.members if m.id == uid), None)

    async def chunk(self, *, cache: bool = True):
        self.chunk_calls += 1
        self.chunked = True
        return self.members


class FakeMessage:
    def __init__(self, content: str, author, guild: FakeGuild, *, ref_msg=None):
        self.content = content
        self.author = author
        self.guild = guild
        self.reference = SimpleNamespace(message_id=123) if ref_msg is not None else None
        self._ref_msg = ref_msg
        self.replies: list[tuple[str, dict]] = []

    async def reply(self, content: str, **kwargs):
        self.replies.append((content, kwargs))
        return SimpleNamespace(content=content, kwargs=kwargs)


class FakeClient:
    def __init__(self, bot_id: int = BOT_ID):
        self.user = SimpleNamespace(id=bot_id)

    async def replied_to(self, message: FakeMessage):
        return message._ref_msg


class FakeInteractionResponse:
    def __init__(self):
        self.sent: list[tuple[str, dict]] = []
        self.edited: list[tuple[str, dict]] = []

    async def send_message(self, content: str, **kwargs):
        self.sent.append((content, kwargs))

    async def edit_message(self, *, content: str, **kwargs):
        self.edited.append((content, kwargs))


class FakeInteraction:
    def __init__(self, user):
        self.user = user
        self.response = FakeInteractionResponse()


def _base_guild(*extra_members: FakeMember, chunked: bool = True) -> FakeGuild:
    bot = FakeMember(BOT_ID, "Horaya", top_role=50, admin=True, bot=True)
    hora = FakeMember(OWNER, "rara", global_name="Hora", top_role=100, admin=True)
    lumi = FakeMember(LUMI, "lumi_u", global_name="Lumi", top_role=90, admin=True)
    return FakeGuild([bot, hora, lumi, *extra_members], owner_id=OWNER, chunked=chunked)


def test_parse_trigger_variants():
    assert moderation.parse_trigger("horaya timeout jordan 10m", BOT_ID) == ("timeout", "jordan 10m")
    assert moderation.parse_trigger("Horaya, mute jordan 1m spam", BOT_ID) == ("timeout", "jordan 1m spam")
    assert moderation.parse_trigger("horaya: untimeout jordan", BOT_ID) == ("untimeout", "jordan")
    assert moderation.parse_trigger("horaya unmute jordan my bad", BOT_ID) == ("untimeout", "jordan my bad")
    assert moderation.parse_trigger(f"<@{BOT_ID}> timeout jordan 5m", BOT_ID) == ("timeout", "jordan 5m")
    assert moderation.parse_trigger(f"<@!{BOT_ID}> untimeout", BOT_ID) == ("untimeout", "")
    assert moderation.parse_trigger("hey horaya timeout jordan 10m", BOT_ID) is None
    assert moderation.parse_trigger("explain timeout", BOT_ID) is None
    assert moderation.parse_trigger("horaya timeouted jordan 10m", BOT_ID) is None


def test_duration_parsing_and_formatting():
    td, idx = moderation.parse_duration_tokens(["1h30m", "spam"], 0)
    assert td == datetime.timedelta(minutes=90) and idx == 1

    td, idx = moderation.parse_duration_tokens(["1h", "30m", "spam"], 0)
    assert td == datetime.timedelta(minutes=90) and idx == 2

    td, idx = moderation.parse_duration_tokens(["2d12h"], 0)
    assert td == datetime.timedelta(hours=60) and idx == 1

    td, idx = moderation.parse_duration_tokens(["5m", "10m", "late"], 0)
    assert td == datetime.timedelta(minutes=5) and idx == 1

    parsed_named_2d = moderation.parse_timeout_args("2d 10m", None)
    assert parsed_named_2d.error is None
    assert parsed_named_2d.target_query == "2d"
    assert parsed_named_2d.duration == datetime.timedelta(minutes=10)

    assert moderation.format_duration(datetime.timedelta(seconds=5400)) == "1h 30m"
    assert moderation.format_duration(datetime.timedelta(days=2)) == "2d"
    assert moderation.format_duration(datetime.timedelta(weeks=1)) == "1w"
    assert moderation.format_duration(datetime.timedelta(seconds=45)) == "45s"
    assert moderation.format_duration(datetime.timedelta(0)) == "0s"


def test_match_members_across_three_names_and_tiers():
    by_user = FakeMember(1001, "jordan_0019", global_name="Ace", nick="Ace")
    by_global = FakeMember(1002, "user_b", global_name="Big Jordan", nick="Bobby")
    by_nick = FakeMember(1003, "user_c", global_name="Charlie", nick="xXJordanXx")

    assert moderation.match_members("jordan", [by_user])[1] == [by_user]
    assert moderation.match_members("jordan", [by_global])[1] == [by_global]
    assert moderation.match_members("jordan", [by_nick])[1] == [by_nick]

    # Exact > prefix > word-start > substring
    exact = FakeMember(1004, "jordan")
    mode, winners = moderation.match_members("jordan", [by_nick, by_global, by_user, exact])
    assert mode == "exact" and winners == [exact]

    mode, winners = moderation.match_members("jordan", [by_nick, by_global, by_user])
    assert mode == "exact" and winners == [by_user]  # prefix beats word-start and substring

    mode, winners = moderation.match_members("jordan", [by_nick, by_global])
    assert mode == "exact" and winners == [by_global]  # word-start beats substring


def test_match_members_unicode_mentions_symbols_ties_and_typos():
    fancy = FakeMember(200100000000000001, "u1", global_name="𝕁𝕠𝕣𝕕𝕒𝕟")
    fullwidth = FakeMember(200200000000000002, "u2", nick="Ｊｏｒｄａｎ")
    accented = FakeMember(200300000000000003, "u3", global_name="Jórdan")
    decorated = FakeMember(200400000000000004, "u4", nick="★ Jordan_0019 ★")

    assert moderation.match_members("jordan", [fancy]) == ("exact", [fancy])
    assert moderation.match_members("jordan", [fullwidth]) == ("exact", [fullwidth])
    assert moderation.match_members("jordan", [accented]) == ("exact", [accented])
    assert moderation.match_members("jordan", [decorated]) == ("exact", [decorated])

    assert moderation.match_members("<@200300000000000003>", [fancy, accented]) == ("exact", [accented])
    assert moderation.match_members("<@!200300000000000003>", [fancy, accented]) == ("exact", [accented])
    assert moderation.match_members("200300000000000003", [fancy, accented]) == ("exact", [accented])

    # Symbol-only query must not match unrelated names
    plain = FakeMember(2005, "alice", global_name="Alice")
    assert moderation.match_members("★", [plain]) == ("none", [])
    assert moderation.match_members("...", [plain, fancy]) == ("none", [])

    # Tie orders closest first
    j_short = FakeMember(2010, "jordan_a", timed_out=False)
    j_long = FakeMember(2011, "jordan_abcdef", timed_out=True)
    mode, winners = moderation.match_members("jordan", [j_long, j_short])
    assert mode == "exact" and winners == [j_short, j_long]

    # prefer_timed_out narrows tie to currently timed-out members
    mode, winners = moderation.match_members("jordan", [j_long, j_short], prefer_timed_out=True)
    assert mode == "exact" and winners == [j_long]

    # Typo fallback
    j_real = FakeMember(2012, "Jordan_0019")
    assert moderation.match_members("jordon", [j_real, plain]) == ("fuzzy", [j_real])

    # Bot is excluded when another member also matches
    bot = FakeMember(BOT_ID, "Horaya", bot=True)
    horaya_fan = FakeMember(201300000000000013, "horaya_fan")
    assert moderation.match_members("horaya", [bot, horaya_fan], bot_id=BOT_ID) == ("exact", [horaya_fan])
    assert moderation.match_members("horaya", [bot], bot_id=BOT_ID) == ("exact", [bot])


def test_handle_message_permissions_and_execution():
    async def scenario():
        jordan = FakeMember(3001, "Jordan_0019", global_name="Jor")
        guild = _base_guild(jordan, chunked=False)
        client = FakeClient()
        hora = guild.get_member(OWNER)
        lumi = guild.get_member(LUMI)
        stranger = FakeMember(STRANGER, "stranger")

        # Non-owner refused
        m1 = FakeMessage("horaya timeout jordan 10m", stranger, guild)
        assert await moderation.handle_message(client, m1, OWNER_IDS) is True
        assert m1.replies[0][0] == moderation.NO
        assert jordan.timeout_calls == []

        # Chunk was called once when guild.chunked was False
        assert guild.chunk_calls == 0  # stranger rejected before chunking

        # Hora succeeds on partial match + combined duration + reason
        m2 = FakeMessage("horaya timeout jordan 1h30m chill", hora, guild)
        assert await moderation.handle_message(client, m2, OWNER_IDS) is True
        assert guild.chunk_calls == 1
        assert len(jordan.timeout_calls) == 1
        until, audit_reason = jordan.timeout_calls[0]
        assert until is not None and "By rara" in audit_reason and "chill" in audit_reason
        reply_text, kwargs = m2.replies[0]
        assert "1h 30m" in reply_text and "chill" in reply_text
        am = kwargs["allowed_mentions"]
        assert not (am.everyone or am.users or am.roles or am.replied_user)

        # Lumi also succeeds (untimeout via reply with reason)
        m3 = FakeMessage("horaya unmute my bad", lumi, guild, ref_msg=FakeMessage("hi", jordan, guild))
        assert await moderation.handle_message(client, m3, OWNER_IDS) is True
        assert jordan.timeout_calls[-1][0] is None
        assert "Removed timeout" in m3.replies[0][0] and "my bad" in m3.replies[0][0]

    asyncio.run(scenario())


def test_handle_message_reply_and_untimeout_flows():
    async def scenario():
        jordan = FakeMember(3001, "Jordan_0019")
        big_jordan = FakeMember(3002, "bj", global_name="Big Jordan", timed_out=True)
        alice = FakeMember(3003, "alice")
        guild = _base_guild(jordan, big_jordan, alice)
        client = FakeClient()
        hora = guild.get_member(OWNER)

        # Reply-to-timeout
        m1 = FakeMessage("horaya timeout 10m chill", hora, guild, ref_msg=FakeMessage("spam", jordan, guild))
        await moderation.handle_message(client, m1, OWNER_IDS)
        assert len(jordan.timeout_calls) == 1
        assert "10m" in m1.replies[0][0]

        # Reply-to-untimeout with no args
        m2 = FakeMessage("horaya untimeout", hora, guild, ref_msg=FakeMessage("spam", jordan, guild))
        await moderation.handle_message(client, m2, OWNER_IDS)
        assert jordan.timeout_calls[-1][0] is None

        # Untimeout when not timed out
        m3 = FakeMessage("horaya untimeout alice", hora, guild)
        await moderation.handle_message(client, m3, OWNER_IDS)
        assert "isn't timed out" in m3.replies[0][0]

        # Untimeout with multi-word name and reason
        m4 = FakeMessage("horaya untimeout big jordan sorry", hora, guild)
        await moderation.handle_message(client, m4, OWNER_IDS)
        assert big_jordan.timeout_calls[-1][0] is None
        assert "sorry" in m4.replies[0][0]

        # Reply to a user who left the server
        left_user = SimpleNamespace(id=777777, name="ghost")
        m5 = FakeMessage("horaya timeout 10m", hora, guild, ref_msg=FakeMessage("bye", left_user, guild))
        await moderation.handle_message(client, m5, OWNER_IDS)
        assert "no longer in this server" in m5.replies[0][0]

    asyncio.run(scenario())


def test_handle_message_tie_and_typo_show_buttons_and_apply_on_click():
    async def scenario():
        j1 = FakeMember(4001, "Jordan_0019")
        j2 = FakeMember(4002, "Joshua")
        guild = _base_guild(j1, j2)
        client = FakeClient()
        hora = guild.get_member(OWNER)

        # Ambiguous tie on 'jo' (Joshua is closer in length than Jordan_0019, so Joshua is first)
        m1 = FakeMessage("horaya timeout jo 10m", hora, guild)
        await moderation.handle_message(client, m1, OWNER_IDS)
        assert j1.timeout_calls == [] and j2.timeout_calls == []
        view = m1.replies[0][1]["view"]
        assert isinstance(view, moderation.ModerationPickView)
        assert len(view.children) == 3  # j2, j1, Cancel
        assert view.children[0].label == "@Joshua"

        # Non-owner clicking button is rejected ephemerally
        stranger_inter = FakeInteraction(FakeMember(STRANGER, "stranger"))
        await view.children[0].callback(stranger_inter)
        assert stranger_inter.response.sent == [(moderation.NO, {"ephemeral": True})]
        assert j1.timeout_calls == [] and j2.timeout_calls == []

        # Click first candidate button as owner
        inter = FakeInteraction(hora)
        await view.children[0].callback(inter)
        assert len(j2.timeout_calls) == 1 and len(j1.timeout_calls) == 0
        assert "Timed out" in inter.response.edited[0][0]

        # Typo 'jordon' offers confirmation button without auto-applying, Cancel dismisses it
        m2 = FakeMessage("horaya timeout jordon 1m", hora, guild)
        await moderation.handle_message(client, m2, OWNER_IDS)
        assert len(j1.timeout_calls) == 0  # unchanged until clicked
        assert "did you mean" in m2.replies[0][0].lower()
        typo_view = m2.replies[0][1]["view"]
        cancel_inter = FakeInteraction(hora)
        await typo_view.children[-1].callback(cancel_inter)
        assert cancel_inter.response.edited[0][0] == "Cancelled."
        assert len(j1.timeout_calls) == 0

    asyncio.run(scenario())


def test_duration_limits_and_guardrails():
    async def scenario():
        admin_member = FakeMember(5001, "adm", admin=True)
        high_role = FakeMember(5002, "mod", top_role=50)
        normal = FakeMember(5003, "norm", top_role=10)
        guild = _base_guild(admin_member, high_role, normal)
        client = FakeClient()
        hora = guild.get_member(OWNER)
        bot = guild.get_member(BOT_ID)

        # Zero and >28d rejected
        m_zero = FakeMessage("horaya timeout norm 0m", hora, guild)
        await moderation.handle_message(client, m_zero, OWNER_IDS)
        assert "greater than 0" in m_zero.replies[0][0]

        m_29d = FakeMessage("horaya timeout norm 29d", hora, guild)
        await moderation.handle_message(client, m_29d, OWNER_IDS)
        assert "28 days" in m_29d.replies[0][0]

        m_5w = FakeMessage("horaya timeout norm 5w", hora, guild)
        await moderation.handle_message(client, m_5w, OWNER_IDS)
        assert "28 days" in m_5w.replies[0][0]

        # 4w accepted and clamped below strict 28d API ceiling
        m_4w = FakeMessage("horaya timeout norm 4w", hora, guild)
        await moderation.handle_message(client, m_4w, OWNER_IDS)
        assert len(normal.timeout_calls) == 1
        until_4w, _ = normal.timeout_calls[0]
        assert until_4w - discord.utils.utcnow() <= moderation.API_MAX_TIMEOUT
        assert "**4w**" in m_4w.replies[0][0]

        # Guardrails: self, owner, admin, equal/higher role
        m_self = FakeMessage(f"horaya timeout <@{BOT_ID}> 1m", hora, guild)
        await moderation.handle_message(client, m_self, OWNER_IDS)
        assert "myself" in m_self.replies[0][0]

        m_owner = FakeMessage("horaya timeout rara 1m", hora, guild)
        await moderation.handle_message(client, m_owner, OWNER_IDS)
        assert "server owner" in m_owner.replies[0][0]

        m_admin = FakeMessage("horaya timeout adm 1m", hora, guild)
        await moderation.handle_message(client, m_admin, OWNER_IDS)
        assert "Admin permission" in m_admin.replies[0][0]

        m_high = FakeMessage("horaya timeout mod 1m", hora, guild)
        await moderation.handle_message(client, m_high, OWNER_IDS)
        assert "highest role" in m_high.replies[0][0]
        assert bot.timeout_calls == []

    asyncio.run(scenario())
