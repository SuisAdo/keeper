"""Watchdog thresholds, real Lane cancellation, restart and host lifecycle."""

from __future__ import annotations

import asyncio
import sqlite3
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import httpx
import pytest

from keeper.channels.intake import Intake
from keeper.channels.manager import ChannelManager
from keeper.config.keeper import KeeperConfig, OrchestratorWatchdogConfig
from keeper.config.paths import RuntimePaths
from keeper.orchestrator import (
    EventKind,
    EventSourceKind,
    KeeperService,
    OrchestratorStore,
    OrchestratorWatchdog,
    TicketStatus,
    WorkerHeartbeat,
    WorkerPool,
    turn_request_to_trigger_event,
)
from keeper.proactive_engine.schedulers.cron.service import CronService
from keeper.proactive_engine.schedulers.cron.types import CronJob, CronPayload
from keeper.providers.base import LLMResponse, ToolCallRequest
from keeper.spine import ChatType, Origin, Source, TurnRequest
from keeper.tracing import semconv, spans
from tests.test_orchestrator_router_worker import make_ticket, wait_idle


@pytest.fixture
def store(tmp_path):
    with OrchestratorStore(tmp_path / "test.db") as store:
        yield store


@pytest.mark.parametrize("heartbeat", [False, True])
async def test_timeout_boundary_and_alert(store, heartbeat):
    pool, alert = Mock(spec=WorkerPool), AsyncMock()
    cfg = OrchestratorWatchdogConfig(stall_timeout_s=10)
    dog = OrchestratorWatchdog(cfg, store, pool, alert, clock=lambda: 111)
    tid = make_ticket(store).ticket_id
    ticket = store.update_ticket(tid, status=TicketStatus.DISPATCHED)
    last = ticket.updated_at
    if heartbeat:
        last = 100
        store.upsert_heartbeat(WorkerHeartbeat(tid, ticket.worker_session_key, "running", last))
    assert await dog.inspect_once(last + 10) == []
    (action,) = await dog.inspect_once(None if heartbeat else last + 11)
    assert action.kind == "stall_timeout" and action.timestamp == last + 11
    pool.cancel_ticket.assert_called_once_with(tid)
    alert.assert_awaited_once_with(action)
    actual = store.get_ticket(tid)
    assert actual.status == TicketStatus.INTERRUPTED_RECOVERABLE
    assert actual.blocked_reason == "watchdog_stall_timeout"
    assert store.get_heartbeat(tid) is None
    assert await dog.inspect_once(last + 99) == []
    assert list(dog.actions) == [action] and dog.stats()["total_trips"] == 1


@pytest.mark.parametrize(
    ("cost", "tokens", "hb_cost", "hb_tokens", "kind"),
    [
        (0.5, 100, 0.5, 100, "error_loop"),
        (0.51, 0, 0, 0, "budget_exceeded"),
        (0, 101, 0, 0, "budget_exceeded"),
        (0, 0, 0.51, 0, "budget_exceeded"),
        (0, 0, 0, 101, "budget_exceeded"),
    ],
)
async def test_trip_priority_and_usage_maximum(store, cost, tokens, hb_cost, hb_tokens, kind):
    cfg = OrchestratorWatchdogConfig(max_ticket_tokens=100, max_consecutive_tool_errors=2)
    pool, alert = Mock(spec=WorkerPool), AsyncMock()
    dog = OrchestratorWatchdog(cfg, store, pool, alert)
    tid = make_ticket(store).ticket_id
    store.update_ticket(tid, status=TicketStatus.VERIFYING, cost_usd=cost, total_tokens=tokens)
    store.upsert_heartbeat(
        WorkerHeartbeat(
            tid,
            "lane",
            "verifying",
            0,
            consecutive_tool_errors=2,
            last_error_signature="edit:E",
            cost_usd=hb_cost,
            total_tokens=hb_tokens,
        )
    )
    (action,) = await dog.inspect_once(999)
    assert action.kind == kind
    assert dog.stats()[kind] == 1
    pool.cancel_ticket.assert_called_once_with(tid)
    alert.assert_awaited_once_with(action)
    actual = store.get_ticket(tid)
    assert actual.status == TicketStatus.BLOCKED
    assert actual.blocked_reason == (
        "watchdog_error_loop:edit:E" if kind == "error_loop" else "watchdog_budget_exceeded"
    )
    assert store.get_heartbeat(tid) is None


@pytest.mark.parametrize("auto", [True, False])
async def test_recovery_after_reopening_sqlite(tmp_path, auto):
    db = tmp_path / "restart.db"
    with OrchestratorStore(db) as before:
        ids = []
        for status in (TicketStatus.DISPATCHED, TicketStatus.RUNNING, TicketStatus.VERIFYING):
            tid = make_ticket(before).ticket_id
            ids.append(tid)
            before.update_ticket(tid, status=status, repair_worktree="saved", total_tokens=45)
            before.upsert_heartbeat(WorkerHeartbeat(tid, "lane", "old", 0))
        untouched = make_ticket(before)
    with OrchestratorStore(db) as after:
        pool = Mock(spec=WorkerPool)
        dog = OrchestratorWatchdog(OrchestratorWatchdogConfig(auto_recover_on_startup=auto), after, pool)
        actions = await dog.recover_on_startup()
        assert {a.ticket_id for a in actions if a.kind == "orphan_recovered"} == set(ids)
        assert not after.find_orphaned_tickets() and not after.list_heartbeats()
        assert after.get_ticket(untouched.ticket_id) == untouched
        for tid in ids:
            recovered = after.get_ticket(tid)
            assert recovered.status == TicketStatus.INTERRUPTED_RECOVERABLE
            assert recovered.blocked_reason == "process_restart"
            assert recovered.repair_worktree == "saved" and recovered.total_tokens == 45
        guidance = "Recovered after process restart; inspect existing worktree/session state and continue."
        assert pool.resume_ticket.call_count == (len(ids) if auto else 0)
        if auto:
            pool.resume_ticket.assert_has_calls([call(tid, guidance=guidance) for tid in ids], any_order=True)
        assert await dog.recover_on_startup() == []
        assert dog.stats()["total_trips"] == 0 and dog.stats()["orphan_recovered"] == 3


async def test_loop_survives_error_and_consumes_all_active_tickets(store, monkeypatch):
    pool = Mock(spec=WorkerPool)
    done = asyncio.Event()
    dog = OrchestratorWatchdog(OrchestratorWatchdogConfig(heartbeat_interval_s=0.005), store, pool)
    tid = make_ticket(store).ticket_id
    store.update_ticket(tid, status=TicketStatus.RUNNING, cost_usd=1)
    for _ in range(100):
        make_ticket(store, bind_subscription=False)

    async def alert(action):
        done.set()
        raise RuntimeError("bad alert")

    dog.on_alert = alert
    original = dog.inspect_once
    attempts = 0

    async def inspect_once():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("transient failure")
        return await original()

    monkeypatch.setattr(dog, "inspect_once", inspect_once)
    await dog.start()
    try:
        await dog.start()
        await asyncio.wait_for(done.wait(), timeout=3)
        assert dog.stats()["running"] and attempts >= 2
        pool.cancel_ticket.assert_called_once_with(tid)
    finally:
        await dog.stop()
        await dog.stop()
    assert not dog.stats()["running"]


def test_im_identity_thread_and_metadata():
    extras = {"root_id": "root", "thread_id": "child", "mentioned_bot": "true", "secret": "omit"}
    source = Source("feishu", "group", "user", ChatType.GROUP, extras=extras)
    req = TurnRequest(Origin.USER, source, "/fix x", message_id="mid", conversation="chat")
    event = turn_request_to_trigger_event(req)
    assert event.source_kind == EventSourceKind.IM and event.event_kind == EventKind.SLASH_COMMAND
    assert event.thread_key == "feishu:group:thread:root"
    assert event.idempotency_key == "feishu:mid"
    assert event.payload == {"chat_type": "group", "mentioned_bot": True}
    req = replace(req, source=replace(source, extras={}), message_id=None)
    first = turn_request_to_trigger_event(req)
    assert first.thread_key == "chat"
    assert turn_request_to_trigger_event(req).event_id == first.event_id
    assert turn_request_to_trigger_event(replace(req, text="y")).event_id != first.event_id
    assert turn_request_to_trigger_event(replace(req, conversation=None)).thread_key == "feishu:group"


async def test_service_webhook_worker_watchdog_and_shutdown(tmp_path, monkeypatch):
    keeper = KeeperConfig()
    keeper.orchestrator.policy.mode = "auto"
    keeper.orchestrator.webhook.gitee_secret = "test-signature"
    paths = RuntimePaths(tmp_path, tmp_path / "state")
    entered = asyncio.Event()
    emitted = []
    monkeypatch.setattr(spans, "emit", emitted.append)
    monkeypatch.setenv("KEEPER_TRACING", "1")

    async def execute(ticket, req, emit, drain):
        if "continue" in req.text:
            return "done"
        entered.set()
        await asyncio.Event().wait()

    provider = Mock()
    provider.chat = AsyncMock(
        return_value=LLMResponse(
            None,
            [
                ToolCallRequest("create", "create_or_bind_ticket", {"kind": "qa"}),
                ToolCallRequest("dispatch", "dispatch_ticket_worker", {}),
                ToolCallRequest("reply", "reply_to_source", {"text": "started"}),
            ],
        )
    )
    service = KeeperService.build(keeper.base, keeper, paths, provider, webhook_port=0, worker_executor=execute)
    await service.start()
    try:
        await service.start()
        port = service.webhook_server.bound_port
        assert port and service.watchdog.stats()["running"]
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            headers = {"X-Gitee-Event": "Issue Hook", "X-Gitee-Token": "test-signature", "X-Gitee-Event-UUID": "id"}
            payload = {
                "action": "open",
                "repository": {"full_name": "team/demo"},
                "issue": {"number": 42, "title": "help", "body": "question"},
            }
            response = await client.post("/webhooks/gitee", headers=headers, json=payload)
            assert response.status_code == 202 and response.json()["processing_status"] == "routed"
            await asyncio.wait_for(entered.wait(), timeout=3)
            stats = (await client.get("/health")).json()["stats"]
            assert stats["store"]["events_total"] == stats["router_llm_calls"] == 1
            assert stats["webhook_port"] == port
            (tid,) = stats["active_ticket_ids"]
            hb = service.store.get_heartbeat(tid)
            (action,) = await service.watchdog.inspect_once(hb.last_heartbeat_at + 999)
            assert action.kind == "stall_timeout"
            await wait_idle(service.worker_pool)
            ticket = service.store.get_ticket(tid)
            assert ticket.status == TicketStatus.INTERRUPTED_RECOVERABLE
            assert ticket.blocked_reason == "watchdog_stall_timeout"
            assert service.store.get_heartbeat(tid) is None
            assert service.store.find_active_subscription(ticket.source_thread_key).ticket_id == tid
            await service.worker_pool.resume_ticket(tid, guidance="continue").result()
            assert service.store.get_ticket(tid).status == TicketStatus.COMPLETED
            await service.worktree_manager.verify_in_clean_worktree(tid, "sha", "", [])
            attrs = {entry["name"]: entry["attributes"] for entry in emitted}
            assert attrs["keeper.event"]["keeper.ticket_id"] == tid
            assert attrs["keeper.router"]["keeper.event_id"] == response.json()["event_id"]
            assert attrs["keeper.watchdog"]["keeper.action_kinds"] == ["stall_timeout"]
            assert attrs["keeper.worker"]["keeper.status"] == "completed"
            assert attrs["keeper.verifier"]["keeper.exit_code"] == 1
    finally:
        await asyncio.gather(service.stop(), service.stop())
    assert not service.watchdog.stats()["running"] and service.webhook_server.bound_port is None
    assert not service.worker_pool.active_ticket_ids()
    with pytest.raises(sqlite3.ProgrammingError):
        service.store.get_summary_stats()
    with OrchestratorStore(paths.state / "keeper.db") as reopened:
        assert reopened.get_ticket(tid).status == TicketStatus.COMPLETED


async def test_channel_and_cron_bridges_and_isolated_cleanup(tmp_path):
    keeper = KeeperConfig()
    keeper.orchestrator.webhook.enabled = False
    keeper.orchestrator.watchdog.enabled = False
    channels = ChannelManager(keeper.base)
    intake = Intake("feishu", SimpleNamespace(allow_from=["*"]))
    channel = SimpleNamespace(name="feishu", intake=intake, start=AsyncMock(), stop=AsyncMock(), send=AsyncMock())
    channels.channels["feishu"] = channel
    cron = CronService(tmp_path / "jobs.json")
    service = KeeperService.build(
        keeper.base, keeper, RuntimePaths(tmp_path, tmp_path), None, channels=channels, cron=cron
    )
    await service.start()
    try:
        assert service.webhook_server is None and not service.watchdog.stats()["running"]
        for _ in range(2):
            await intake.publish(
                "user", "chat", "/fix this", metadata={"chat_type": "group", "message_id": "mid", "thread_id": "topic"}
            )
        await service.delivery_hub.wait_idle("feishu")
        channel.send.assert_awaited_once()
        (row,) = service.store.list_events()
        assert row["processing_status"] == "denied" and row["idempotency_key"] == "feishu:mid"
        assert row["thread_key"] == "feishu:chat:thread:topic"
        job = CronJob("job", "query", payload=CronPayload(message="/status", channel="feishu", to="chat"))
        await cron.on_job(job)
        row = service.store.list_events()[0]
        assert row["source_kind"] == "cron" and row["event_kind"] == "cron.tick"
        assert row["processing_status"] == "routed"
        channels.quiesce_intake = AsyncMock(side_effect=RuntimeError("one broken callback"))
    finally:
        await service.stop()
    assert cron.on_job is None
    channel.stop.assert_awaited_once()
    with pytest.raises(sqlite3.ProgrammingError):
        service.store.list_events()


def test_partial_trace_objects_are_safe():
    for extract in (
        semconv.keeper_event,
        semconv.keeper_router,
        semconv.keeper_worker,
        semconv.keeper_verifier,
        semconv.keeper_watchdog,
    ):
        span = Mock()
        extract(span, {}, None, ValueError())
        extract(span, {"event": object()}, object(), None)
        assert span.set.call_count == 2
