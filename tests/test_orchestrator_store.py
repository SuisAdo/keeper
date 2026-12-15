"""Orchestrator 配置、领域模型与 SQLite 持久化契约。"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError

from keeper.config import KeeperConfig, load_config, load_keeper_config
from keeper.orchestrator import (
    ACTIVE_TICKET_STATUSES,
    TERMINAL_TICKET_STATUSES,
    ActorRole,
    AdmissionVerdict,
    CandidateEvidence,
    EventKind,
    EventSourceKind,
    OrchestratorStore,
    PolicyAction,
    PolicyAuditRecord,
    TicketKind,
    TicketRecord,
    TicketStatus,
    TriggerEvent,
    WorkerCompletionReceipt,
    WorkerHeartbeat,
)


def test_defaults_are_independent_and_observe_only(tmp_path: Path) -> None:
    first = KeeperConfig().orchestrator
    loaded = load_keeper_config(tmp_path / "missing.json").orchestrator
    assert first == loaded
    assert first.policy.mode == "observe"
    assert first.forge.require_human_approval is True
    assert first.state_db_filename == "keeper.db"
    assert first.webhook.host == "127.0.0.1"
    assert first.webhook.max_body_bytes == 2 * 1024 * 1024
    assert first.worker.use_worktree_isolation is True
    assert first.watchdog.max_ticket_tokens == 200_000
    first.policy.proactive_keywords.clear()
    first.worker.acceptance_commands.append("pytest")
    assert "报错" in loaded.policy.proactive_keywords
    assert loaded.worker.acceptance_commands == []


@pytest.mark.parametrize(
    ("model_key", "bot_key", "worker_key"),
    [("routerModel", "botActorIds", "maxConcurrent"), ("router_model", "bot_actor_ids", "max_concurrent")],
)
def test_config_aliases_and_unknown_fields(tmp_path: Path, model_key: str, bot_key: str, worker_key: str) -> None:
    path = tmp_path / "config.json"
    data = {
        "orchestrator": {
            model_key: "router",
            "policy": {"mode": "auto", bot_key: ["bot"]},
            "worker": {worker_key: 5},
            "watchdog": {"stall_timeout_s": 42},
            "forge": {"provider": "gitee", "baseBranch": "dev"},
        }
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = load_keeper_config(path)
    assert loaded.orchestrator == KeeperConfig.model_validate(data).orchestrator
    assert loaded.base == load_config(path) == KeeperConfig().base
    assert loaded.orchestrator.router_model == "router"
    assert loaded.orchestrator.policy.bot_actor_ids == ["bot"]
    assert loaded.orchestrator.policy.mode == "auto"
    assert loaded.orchestrator.worker.max_concurrent == 5
    assert loaded.orchestrator.watchdog.stall_timeout_s == 42
    assert loaded.orchestrator.forge.base_branch == "dev"
    for invalid in ({"typo": 1}, {"policy": {"typo": True}}):
        path.write_text(json.dumps({"orchestrator": invalid}), encoding="utf-8")
        with pytest.raises(ValidationError, match="extra_forbidden"):
            KeeperConfig.model_validate({"orchestrator": invalid})
        with pytest.raises(ValidationError, match="extra_forbidden"):
            load_keeper_config(path)


def test_orchestrator_config_survives_token_wise_migration(tmp_path: Path) -> None:
    data = {
        "orchestrator": {
            "policy": {"mode": "off", "allowMemberQa": False, "maintainers": ["owner"]},
            "router_model": "canonical",
        },
        "tokenWise": {"enabled": False},
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    for config in (KeeperConfig.model_validate(data), load_keeper_config(path)):
        assert config.orchestrator.router_model == "canonical"
        assert config.orchestrator.policy.mode == "off"
        assert config.orchestrator.policy.allow_member_qa is False
        assert config.orchestrator.policy.maintainers == ["owner"]
        assert config.token_wise is config.call_efficiency
        assert config.call_efficiency.effective_mode == "off"
    assert data == json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def store(tmp_path: Path) -> Iterator[OrchestratorStore]:
    with OrchestratorStore(tmp_path / "state" / "keeper.db") as db:
        yield db


@pytest.fixture
def event() -> TriggerEvent:
    return TriggerEvent(
        event_id="e1",
        idempotency_key="im:m1",
        source_kind=EventSourceKind.IM,
        event_kind=EventKind.SLASH_COMMAND,
        channel="im",
        chat_id="c1",
        thread_key="im:c1:thread",
        actor_id="u1",
        actor_role=ActorRole.MAINTAINER,
        title="登录失败",
        raw_text="/fix 登录失败",
        payload={"message": {"tags": ["报错", "bug"]}},
        message_id="m1",
        reply_to_chat_id="c2",
        created_at=10.0,
    )


def _create_ticket(db: OrchestratorStore, thread: str = "im:c1:thread", *, bind: bool = True) -> TicketRecord:
    return db.create_ticket(
        kind=TicketKind.CODE_FIX,
        title="登录失败",
        goal="修复并验证",
        source_channel="im",
        source_chat_id="c1",
        source_thread_key=thread,
        requester_id="u1",
        repo="org/project",
        acceptance_commands=["pytest -q", "ruff check"],
        metadata={"labels": ["登录"]},
        external_ref={"issue": 12},
        bind_subscription=bind,
    )


def test_json_roundtrip_and_bounded_receipt(event: TriggerEvent) -> None:
    restored = TriggerEvent.from_dict(json.loads(json.dumps(event.to_dict())))
    assert restored == event
    assert restored.event_kind is EventKind.SLASH_COMMAND
    assert restored.source_kind is EventSourceKind.IM
    assert restored.actor_role is ActorRole.MAINTAINER
    receipt = WorkerCompletionReceipt(
        ticket_id="T-12345678",
        status=TicketStatus.VERIFICATION_FAILED,
        summary="测试未通过" * 1000,
        changed_files=("a" * 1200,) * 8,
        exit_code=1,
        patch_path="p" * 2000,
        cost_usd=0.125,
        total_tokens=1024,
        duration_ms=350.5,
        error="timeout" * 1000,
    )
    copy = WorkerCompletionReceipt.from_dict(json.loads(json.dumps(receipt.to_dict())))
    assert copy == receipt
    assert copy.status is TicketStatus.VERIFICATION_FAILED
    compact = copy.to_compact_text()
    assert len(compact) < 1200
    assert receipt.ticket_id in compact and receipt.status.value in compact
    assert "timeout" in compact and "测试未通过" in compact


def test_inbox_deduplication_and_partial_status_updates(store: OrchestratorStore, event: TriggerEvent) -> None:
    assert store.record_inbound_event(event) is True
    assert store.get_event(event.event_id)["processing_status"] == "received"
    store.update_event_status(
        event.event_id,
        admission_verdict=AdmissionVerdict.EXPLICIT_COMMAND,
        policy_action=PolicyAction.ROUTE_TO_COORDINATOR,
        processing_status="routed",
        ticket_id="T-12345678",
    )
    assert store.record_inbound_event(event) is False
    assert store.record_inbound_event(replace(event, event_id="retry", raw_text="duplicate")) is False
    assert store.get_event("retry") is None
    row = store.get_event(event.event_id)
    assert TriggerEvent.from_dict(row) == event
    assert row["processing_status"] == "routed"
    assert row["admission_verdict"] == "explicit_command"
    assert row["policy_action"] == "route_to_coordinator"
    assert row["ticket_id"] == "T-12345678"
    store.update_event_status(event.event_id, processing_status="failed", error="timeout")
    failed = store.get_event(event.event_id)
    assert failed["error"] == "timeout" and failed["ticket_id"] == row["ticket_id"]
    with pytest.raises(ValueError, match="processing_status"):
        store.update_event_status(event.event_id, processing_status="unknown")
    with pytest.raises(sqlite3.IntegrityError):
        store.record_inbound_event(replace(event, idempotency_key="different"))
    assert store.record_inbound_event(replace(event, event_id="e2", idempotency_key="im:m2", created_at=11))
    assert store.list_events(processing_status="failed") == [failed]
    assert store.list_events(limit=1)[0]["event_id"] == "e2"
    assert store.get_summary_stats()["events_total"] == 2


def test_ticket_lifecycle_and_evidence_survive_reopen(tmp_path: Path) -> None:
    path = tmp_path / "store.db"
    with OrchestratorStore(path) as db:
        ticket = _create_ticket(db)
        key = ticket.ticket_id
        assert re.fullmatch(r"T-[0-9a-f]{8}", key)
        assert ticket.status is TicketStatus.OPEN
        assert ticket.worker_session_key == f"worker:{key}"
        assert ticket.acceptance_commands == ("pytest -q", "ruff check")
        assert ticket.external_ref == {"issue": 12}
        assert ticket.metadata == {"labels": ["登录"]}
        assert db.find_active_subscription(ticket.source_thread_key) == ticket
        for status in (
            TicketStatus.DISPATCHED,
            TicketStatus.RUNNING,
            TicketStatus.VERIFYING,
            TicketStatus.VERIFICATION_FAILED,
            TicketStatus.RUNNING,
            TicketStatus.VERIFYING,
        ):
            current = db.update_ticket(key, status=status)
            assert current.status is status
            assert db.list_tickets(status=status) == [current]
            assert db.find_active_subscription(ticket.source_thread_key) == current
        evidence = CandidateEvidence(
            base_sha="abc",
            head_sha="def",
            patch_path="candidate.patch",
            patch_sha256="a" * 64,
            changed_files=("login.py", "test_login.py"),
            verifier_commands=ticket.acceptance_commands,
            exit_code=0,
            log_excerpt="通过",
            cost_usd=0.25,
            total_tokens=300,
        )
        assert CandidateEvidence.from_dict(json.loads(json.dumps(evidence.to_dict()))) == evidence
        ready = db.update_ticket(
            key,
            status=TicketStatus.CANDIDATE_READY,
            evidence=evidence,
            base_sha=evidence.base_sha,
            repair_worktree="repairs/login",
            attempt_count=2,
            result_summary="已通过验证",
            metadata={"attempt": 2},
            external_ref={"pr": 15},
        )
        assert db.find_active_subscription(ticket.source_thread_key) == ready
    with OrchestratorStore(path) as db:
        saved = db.get_ticket(key)
        assert saved == ready
        assert saved.evidence == evidence
        assert saved.metadata == {"attempt": 2} and saved.external_ref == {"pr": 15}
        assert saved.attempt_count == 2 and saved.base_sha == "abc"
        assert saved.updated_at >= saved.created_at == ticket.created_at
        assert db.list_tickets(status=TicketStatus.OPEN) == []
        with pytest.raises(ValueError, match="Unsupported ticket fields"):
            db.update_ticket(key, requester_id="other", metadata={})
        with pytest.raises(ValueError, match="TicketStatus"):
            db.update_ticket(key, status="unknown", evidence=None)
        assert db.get_ticket(key) == saved
        delivered = db.update_ticket(key, status=TicketStatus.APPROVED_DELIVERED)
        assert delivered.evidence == evidence
        assert db.find_active_subscription(ticket.source_thread_key) is None
        assert db.get_summary_stats()["active_subscriptions"] == 0


async def test_concurrent_deduplication_and_usage_across_connections(tmp_path: Path, event: TriggerEvent) -> None:
    path = tmp_path / "concurrent.db"
    with OrchestratorStore(path) as first, OrchestratorStore(path) as second:
        stores = (first, second)
        async with asyncio.timeout(15):
            accepted = await asyncio.gather(
                *(stores[i % 2].record_inbound_event_async(replace(event, event_id=f"e{i}")) for i in range(12))
            )
            assert sum(accepted) == 1
            ticket = _create_ticket(first)
            key = ticket.ticket_id
            await first.update_ticket_async(key, cost_usd=0.25, total_tokens=10)
            snapshots = await asyncio.gather(*(stores[i % 2].add_ticket_usage_async(key, 0.01, 5) for i in range(40)))
        assert sorted(record.total_tokens for record in snapshots) == list(range(15, 211, 5))
        current = await second.get_ticket_async(key)
        assert current.total_tokens == 210
        assert current.cost_usd == pytest.approx(0.65)
        stats = await first.get_summary_stats_async()
        assert stats["events_total"] == 1 and stats["tickets_total"] == 1
        assert stats["total_tokens"] == 210 and stats["total_cost_usd"] == pytest.approx(0.65)
        first.update_ticket(key, cost_usd=0.1, total_tokens=5)
        assert second.get_ticket(key).total_tokens == 5
        assert second.get_ticket(key).cost_usd == 0.1


@pytest.mark.parametrize("terminal", [TicketStatus.COMPLETED, TicketStatus.CANCELLED, TicketStatus.APPROVED_DELIVERED])
def test_subscription_rebinding_and_terminal_deactivation(store: OrchestratorStore, terminal: TicketStatus) -> None:
    assert terminal in TERMINAL_TICKET_STATUSES
    first = _create_ticket(store, "thread")
    second = _create_ticket(store, "other", bind=False)
    assert store.find_active_subscription("other") is None
    store.bind_subscription("thread", second.ticket_id)
    store.deactivate_ticket_subscriptions(first.ticket_id)
    assert store.find_active_subscription("thread") == second
    store.unbind_subscription("thread")
    assert store.find_active_subscription("thread") is None
    for thread in ("thread", "other"):
        store.bind_subscription(thread, second.ticket_id)
    store.deactivate_ticket_subscriptions(second.ticket_id)
    assert store.get_summary_stats()["active_subscriptions"] == 0
    for thread in ("thread", "other"):
        store.bind_subscription(thread, second.ticket_id)
    store.update_ticket(second.ticket_id, status=TicketStatus.BLOCKED, blocked_reason="needs input")
    assert store.find_active_subscription("thread") is None
    assert store.get_summary_stats()["active_subscriptions"] == 0
    store.update_ticket(second.ticket_id, status=TicketStatus.RUNNING, blocked_reason="")
    assert store.get_summary_stats()["active_subscriptions"] == 2
    store.update_ticket(second.ticket_id, status=terminal)
    assert store.find_active_subscription("thread") is None
    assert store.find_active_subscription("other") is None
    # 即使后续重开工单，也不能自动抢回旧订阅。
    store.update_ticket(second.ticket_id, status=TicketStatus.OPEN)
    assert store.get_summary_stats()["active_subscriptions"] == 0


def test_wal_foreign_keys_and_atomic_subscription_creation(store: OrchestratorStore) -> None:
    assert store._conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert store._conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    assert store._conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError):
        store.bind_subscription("thread", "missing")
    store._conn.execute(
        """
        CREATE TEMP TRIGGER fail_subscription BEFORE INSERT ON ticket_subscriptions
        BEGIN SELECT RAISE(ABORT, 'subscription error'); END
        """
    )
    with pytest.raises(sqlite3.IntegrityError, match="subscription error"):
        _create_ticket(store)
    assert store.list_tickets() == []


def test_heartbeat_snapshots_and_error_signatures(store: OrchestratorStore) -> None:
    ticket = _create_ticket(store)
    hb = WorkerHeartbeat(
        ticket_id=ticket.ticket_id,
        worker_session_key=ticket.worker_session_key,
        phase="repair",
        last_heartbeat_at=10.0,
        last_tool_name="verify",
        consecutive_tool_errors=1,
        last_error_signature="TimeoutError",
        iteration=3,
        cost_usd=0.05,
        total_tokens=240,
    )
    with pytest.raises(sqlite3.IntegrityError):
        store.upsert_heartbeat(replace(hb, ticket_id="missing"))
    store.upsert_heartbeat(hb)
    latest = replace(hb, last_heartbeat_at=11.0, consecutive_tool_errors=2, iteration=4)
    store.upsert_heartbeat(latest)
    store.upsert_heartbeat(hb)
    assert store.get_heartbeat(ticket.ticket_id) == latest
    assert store.list_heartbeats() == [latest]
    reset = replace(latest, last_heartbeat_at=12.0, consecutive_tool_errors=0, last_error_signature="")
    store.upsert_heartbeat(reset)
    assert store.get_heartbeat(ticket.ticket_id) == reset
    store.delete_heartbeat(ticket.ticket_id)
    assert store.get_heartbeat(ticket.ticket_id) is None
    assert store.list_heartbeats() == []


def test_policy_audit_filters_and_stats(store: OrchestratorStore, event: TriggerEvent) -> None:
    store.record_inbound_event(event)
    observed = PolicyAuditRecord(
        audit_id="audit-1",
        event_id=event.event_id,
        thread_key=event.thread_key,
        actor_id=event.actor_id,
        actor_role=event.actor_role,
        admission_verdict=AdmissionVerdict.EXPLICIT_COMMAND,
        policy_mode="observe",
        policy_action=PolicyAction.OBSERVE_LOG,
        would_accept=True,
        reason="仅观察",
        ticket_id=None,
        created_at=10.0,
    )
    denied = replace(
        observed,
        audit_id="audit-2",
        actor_role=ActorRole.MEMBER,
        policy_mode="auto",
        policy_action=PolicyAction.DENY,
        would_accept=False,
        reason="需要维护者",
        created_at=11.0,
    )
    store.record_policy_audit(observed)
    store.record_policy_audit(denied)
    assert store.list_policy_audits(policy_mode="observe") == [observed]
    assert store.list_policy_audits(limit=1) == [denied]
    latest, earlier = store.list_policy_audits()
    assert latest.would_accept is False and earlier.would_accept is True
    assert latest.actor_role is ActorRole.MEMBER
    assert latest.policy_action is PolicyAction.DENY
    assert latest.admission_verdict is AdmissionVerdict.EXPLICIT_COMMAND
    stats = store.get_summary_stats()
    assert stats["policy_audits_total"] == 2
    assert stats["total_cost_usd"] == 0.0 and stats["total_tokens"] == 0


def test_restart_only_recovers_in_flight_tickets_once(tmp_path: Path) -> None:
    path = tmp_path / "restart.db"
    in_flight = {TicketStatus.DISPATCHED, TicketStatus.RUNNING, TicketStatus.VERIFYING}
    assert ACTIVE_TICKET_STATUSES == in_flight | {TicketStatus.OPEN, TicketStatus.INTERRUPTED_RECOVERABLE}
    with OrchestratorStore(path) as before:
        original = {}
        for status in TicketStatus:
            ticket = _create_ticket(before, thread=status.value)
            original[status] = before.update_ticket(ticket.ticket_id, status=status, cost_usd=0.125, total_tokens=10)
    with OrchestratorStore(path) as after:
        orphans = after.find_orphaned_tickets()
        expected_ids = {original[status].ticket_id for status in in_flight}
        assert {ticket.ticket_id for ticket in orphans} == expected_ids
        recovered = after.mark_orphans_recoverable()
        assert {ticket.ticket_id for ticket in recovered} == expected_ids
        for ticket in recovered:
            assert ticket.status is TicketStatus.INTERRUPTED_RECOVERABLE
            assert ticket.blocked_reason == "process_restart"
            assert after.find_active_subscription(ticket.source_thread_key) == ticket
        for status, ticket in original.items():
            if status not in in_flight:
                assert after.get_ticket(ticket.ticket_id) == ticket
        assert after.mark_orphans_recoverable("retry") == []
        assert after.find_orphaned_tickets() == []
        stats = after.get_summary_stats()
        assert stats["tickets_by_status"]["interrupted_recoverable"] == 4
        assert stats["tickets_total"] == len(TicketStatus)
        assert stats["total_cost_usd"] == 0.125 * len(TicketStatus)
        assert stats["total_tokens"] == 10 * len(TicketStatus)
        assert stats["active_subscriptions"] == 7
