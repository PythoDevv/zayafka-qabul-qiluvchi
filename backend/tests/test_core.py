"""Core flow tests. They DROP and recreate all tables, so they refuse to run
unless ALLOW_DB_WIPE=1 — point DATABASE_URL at a throwaway Postgres."""

from __future__ import annotations

import os
from datetime import timedelta
from types import SimpleNamespace

import pytest
from aiogram.exceptions import TelegramBadRequest
from sqlalchemy import select, update

if os.environ.get("ALLOW_DB_WIPE") != "1":
    pytest.skip("set ALLOW_DB_WIPE=1 with a throwaway DATABASE_URL", allow_module_level=True)

from app import services as svc  # noqa: E402
from app.db import Base, SessionLocal, engine, utcnow  # noqa: E402
from app.models import Broadcast, Channel, ChannelEvent, ChannelMember, JoinRequest, LimitTx, User  # noqa: E402
from app.worker import Approver  # noqa: E402


@pytest.fixture(autouse=True)
async def fresh_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield


class FakeBot:
    id = 1

    def __init__(self, gone: set[int] = frozenset()) -> None:
        self.gone, self.approved, self.sent = gone, [], []

    async def send_message(self, chat_id: int, text: str, **kw) -> None:
        self.sent.append((chat_id, text))

    async def approve_chat_join_request(self, chat_id: int, user_id: int) -> bool:
        if user_id in self.gone:
            raise TelegramBadRequest(method=None, message="Bad Request: HIDE_REQUESTER_MISSING")
        self.approved.append(user_id)
        return True


class FakeRedis:
    async def set(self, *a, **k):
        return True


async def seed(limit: int, pending: int, *, auto: bool = False, budget: int = 0) -> None:
    async with SessionLocal() as s:
        await svc.set_setting(s, "start_bonus", 0)
        await s.commit()
        user, _ = await svc.upsert_user(s, 10, "Owner")
        user.limit_balance = limit
        s.add(Channel(id=-100, owner_id=10, title="Ch", bot_is_admin=True, bot_can_invite=True,
                      auto_approve=auto, approve_budget=budget))
        await s.commit()
        for i in range(pending):
            await svc.save_join_request(s, -100, 1000 + i, f"u{i}", None,
                                        utcnow() - timedelta(minutes=pending - i), source="update")
        await s.commit()


async def drain(ap: Approver) -> None:
    for _ in range(20):
        ids = await ap.channels_with_work()
        if not ids:
            return
        for cid in ids:
            await ap.process(cid)


async def test_budget_and_limit_are_respected():
    await seed(limit=7, pending=10, budget=5)
    bot = FakeBot()
    await drain(Approver(bot, FakeRedis()))
    assert bot.approved == [1000, 1001, 1002, 1003, 1004]  # oldest first, budget 5
    async with SessionLocal() as s:
        user = await s.get(User, 10)
        ch = await s.get(Channel, -100)
        assert (user.limit_balance, user.approved_total) == (2, 5)
        assert (ch.approve_budget, ch.approved_count) == (0, 5)
        assert await s.scalar(select(LimitTx.delta).where(LimitTx.reason == "approve")) == -5


async def test_auto_stops_at_zero_limit_and_gone_is_free():
    await seed(limit=4, pending=10, auto=True)
    bot = FakeBot(gone={1001})
    ap = Approver(bot, FakeRedis())
    await drain(ap)
    await ap.notify_limit_out()
    assert len(bot.sent) == 1 and bot.sent[0][0] == 10  # owner warned: limit 0, requests waiting
    # 1001 cancelled: not charged, so 4 real approvals fit in limit 4.
    assert bot.approved == [1000, 1002, 1003, 1004]
    async with SessionLocal() as s:
        assert (await s.get(User, 10)).limit_balance == 0
        st = dict((await s.execute(select(JoinRequest.user_id, JoinRequest.status))).all())
        assert st[1001] == "gone" and st[1005] == "pending"


async def test_scan_does_not_reopen_fresh_approval_but_update_does():
    await seed(limit=0, pending=1)
    async with SessionLocal() as s:
        req = await s.scalar(select(JoinRequest))
        scan_started = utcnow()
        req.status, req.processed_at = "approved", utcnow()
        await s.commit()
        await svc.save_join_request(s, -100, 1000, "u", None, utcnow(), source="scan", scan_started=scan_started)
        await s.commit()
        assert (await s.scalar(select(JoinRequest.status))) == "approved"
        await svc.save_join_request(s, -100, 1000, "u", None, utcnow(), source="update")
        await s.commit()
        assert (await s.scalar(select(JoinRequest.status).execution_options(populate_existing=True))) == "pending"


async def test_referral_paid_once_and_start_bonus():
    async with SessionLocal() as s:
        await svc.set_setting(s, "start_bonus", 100)
        await svc.set_setting(s, "referral_reward", 1000)
        await s.commit()
        await svc.upsert_user(s, 1, "Inviter")
        invited, created = await svc.upsert_user(s, 2, "Friend")
        assert created
        invited.referred_by = 1
        await s.commit()
        assert await svc.pay_referral(s, 2) == (1, 1000)
        assert await svc.pay_referral(s, 2) is None
        inviter = await s.get(User, 1, populate_existing=True)
        assert inviter.limit_balance == 1100


async def test_api_me_and_approve(monkeypatch):
    from httpx import ASGITransport, AsyncClient

    from app.api import main as api
    from app.config import settings

    monkeypatch.setattr(settings, "env", "dev")
    monkeypatch.setattr(settings, "dev_auth_user_id", 10)
    await seed(limit=50, pending=3)

    async def no_gate(*a, **k):
        return []

    monkeypatch.setattr(svc, "unjoined_channels", no_gate)

    class R:
        async def publish(self, *a):
            return 1

    api.app.state.redis, api.app.state.bot = R(), SimpleNamespace()
    async with AsyncClient(transport=ASGITransport(app=api.app), base_url="http://t") as c:
        me = (await c.get("/api/v1/me")).json()
        assert (me["limit"], me["channels"], me["pending"]) == (50, 1, 3)
        assert (await c.post("/api/v1/channels/-100/approve", json={})).json() == {"approve_budget": 3}
        assert (await c.get("/api/v1/channels/-100")).json()["approve_budget"] == 3
        assert (await c.get("/api/v1/admin/stats")).status_code == 403


async def test_gate_join_request_counts_as_subscribed():
    class MemRedis:
        def __init__(self) -> None:
            self.d: dict[str, str] = {}

        async def get(self, k):
            return self.d.get(k)

        async def set(self, k, v, ex=None):
            self.d[k] = v

    class GateBot:
        async def get_chat_member(self, chat_id, user_id):
            return SimpleNamespace(status="left")

    r, bot = MemRedis(), GateBot()
    req = [{"id": -1001, "title": "A", "url": "u", "chat": "-1001"}]
    async with SessionLocal() as s:
        await svc.set_setting(s, "required_channels", req)
        await s.commit()
        assert await svc.unjoined_channels(bot, r, 7, req) == req
        assert await svc.mark_gate_request(s, r, -1002, 7) is False  # not a required channel
        assert await svc.mark_gate_request(s, r, -1001, 7) is True
    assert await svc.unjoined_channels(bot, r, 7, req) == []
    assert await svc.unjoined_channels(bot, r, 8, req) == req  # other users still gated


# ── Roles, channel helper admins, journal, broadcasts ────────────────────


def api_client(monkeypatch, redis=None):
    from httpx import ASGITransport, AsyncClient

    from app.api import main as api
    from app.config import settings

    monkeypatch.setattr(settings, "env", "dev")
    monkeypatch.setitem(settings.__dict__, "admin_id_set", {1})  # cached_property

    async def no_gate(*a, **k):
        return []

    monkeypatch.setattr(svc, "unjoined_channels", no_gate)

    class R:
        def __init__(self):
            self.d = {}

        async def publish(self, *a):
            return 1

        async def set(self, k, v, ex=None, nx=False):
            self.d[k] = v
            return True

    api.app.state.redis, api.app.state.bot = redis or R(), SimpleNamespace()

    def as_user(uid: int) -> None:
        monkeypatch.setattr(settings, "dev_auth_user_id", uid)

    return AsyncClient(transport=ASGITransport(app=api.app), base_url="http://t/api/v1"), as_user, api.app.state.redis


async def test_admin_roles(monkeypatch):
    async with SessionLocal() as s:
        for uid, name, uname in ((1, "Boss", "boss"), (2, "Helper", "helper"), (3, "Plain", None)):
            await svc.upsert_user(s, uid, name, None, uname)
    c, as_user, _ = api_client(monkeypatch)
    async with c:
        as_user(2)
        assert (await c.get("/admin/stats")).status_code == 403
        as_user(1)
        res = await c.post("/admin/admins", json={"query": "@Helper"})
        assert res.json().get("id") == 2, res.text
        assert (await c.post("/admin/admins", json={"query": "999"})).status_code == 404
        assert {a["id"]: a["super"] for a in (await c.get("/admin/admins")).json()} == {1: True, 2: False}
        as_user(2)  # regular admin: stats/ban yes, limits/settings/admins no
        assert (await c.get("/admin/stats")).status_code == 200
        assert (await c.post("/admin/users/3/block", json={"blocked": True})).status_code == 200
        assert (await c.post("/admin/users/1/block", json={"blocked": True})).status_code == 403
        assert (await c.post("/admin/users/3/limit", json={"delta": 500})).status_code == 403
        assert (await c.get("/admin/settings")).status_code == 403
        assert (await c.get("/admin/admins")).status_code == 403
        as_user(1)
        assert (await c.post("/admin/users/3/limit", json={"delta": 500})).status_code == 200
        assert (await c.delete("/admin/admins/2")).status_code == 200
        as_user(2)
        assert (await c.get("/admin/stats")).status_code == 403


async def test_channel_helper_admins_and_journal(monkeypatch):
    await seed(limit=50, pending=3)
    async with SessionLocal() as s:
        for uid in (20, 21, 22):
            await svc.upsert_user(s, uid, f"u{uid}")
        s.add_all([ChannelMember(channel_id=-100, user_id=20, role="manager"),
                   ChannelMember(channel_id=-100, user_id=21, role="viewer")])
        await s.commit()
    c, as_user, r = api_client(monkeypatch)
    async with c:
        as_user(20)  # manager: sees it, may approve, may not manage members
        assert [(x["id"], x["role"]) for x in (await c.get("/channels")).json()] == [(-100, "manager")]
        assert (await c.post("/channels/-100/approve", json={"count": 2})).status_code == 200
        assert (await c.post("/channels/-100/invite", json={"role": "viewer"})).status_code == 403
        as_user(21)  # viewer: read-only
        assert (await c.get("/channels/-100")).json()["role"] == "viewer"
        assert (await c.get("/channels/-100/stats")).status_code == 200
        assert (await c.patch("/channels/-100", json={"auto_approve": True})).status_code == 403
        as_user(22)  # outsider
        assert (await c.get("/channels/-100")).status_code == 404
        as_user(10)  # owner
        link = (await c.post("/channels/-100/invite", json={"role": "manager"})).json()["link"]
        assert "?start=m" in link and any(k.startswith("cminv:") for k in r.d)
        assert len((await c.get("/channels/-100/members")).json()) == 2
        j = (await c.get("/channels/-100/journal")).json()
        assert [(e["kind"], e["count"], e["actor"]) for e in j] == [("approve_order", 2, "u20")]
        assert (await c.delete("/channels/-100")).status_code == 200  # unlink drops helper admins
        as_user(20)
        assert (await c.get("/channels")).json() == []


async def test_bot_approvals_merge_into_one_journal_row():
    await seed(limit=100, pending=5, budget=5)
    await drain(Approver(FakeBot(), FakeRedis()))
    async with SessionLocal() as s:
        await svc.log_approved(s, -100, 3)
        await s.commit()
        rows = (await s.execute(select(ChannelEvent.kind, ChannelEvent.count))).all()
    assert rows == [("approved", 8)]


async def test_copy_broadcast_stops_and_reports(monkeypatch):
    from app import worker

    monkeypatch.setattr(worker, "pace", worker.Pace(10_000))
    async with SessionLocal() as s:
        for uid in range(1, 121):
            await svc.upsert_user(s, uid, f"u{uid}")
        b = Broadcast(from_chat_id=1, message_id=77, buttons=[[{"text": "A", "url": "https://t.me/a"}]],
                      status="running", total=120, status_chat_id=1, status_msg_id=5)
        s.add(b)
        await s.commit()
        bid = b.id

    class CastBot:
        def __init__(self):
            self.copied, self.edits = [], []

        async def copy_message(self, uid, from_chat, mid, reply_markup=None):
            assert (from_chat, mid) == (1, 77) and reply_markup.inline_keyboard[0][0].url == "https://t.me/a"
            self.copied.append(uid)
            if len(self.copied) == 60:  # an admin presses stop mid-way
                async with SessionLocal() as s2:
                    await s2.execute(update(Broadcast).values(status="stopped"))
                    await s2.commit()

        async def edit_message_text(self, text, **kw):
            self.edits.append((text, kw.get("reply_markup")))

    bot = CastBot()
    await worker.send_broadcast(bot, bid)
    assert len(bot.copied) == 100  # finishes the current batch of 50, then stops
    assert "To'xtatildi" in bot.edits[-1][0] and bot.edits[-1][1] is None
    async with SessionLocal() as s:
        b = await s.get(Broadcast, bid)
        assert (b.status, b.sent, b.last_user_id) == ("stopped", 100, 100)


def test_parse_buttons_and_greet():
    from app.bot_admin import parse_buttons

    assert parse_buttons("Kanal - https://t.me/k\nA - https://a.uz | B - https://b.uz") == [
        [{"text": "Kanal", "url": "https://t.me/k"}],
        [{"text": "A", "url": "https://a.uz"}, {"text": "B", "url": "https://b.uz"}]]
    with pytest.raises(ValueError):
        parse_buttons("no link here")
    assert svc.render_greet("Hi {ism} → {kanal}", "<b>", "A&B") == "Hi &lt;b&gt; → A&amp;B"
