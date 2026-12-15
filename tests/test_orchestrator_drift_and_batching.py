"""离线验证话题微批、准入评分和 Worker 目标偏离熔断。"""

from __future__ import annotations

import asyncio
import sqlite3
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from keeper.config.keeper import OrchestratorConfig, OrchestratorPolicyConfig, OrchestratorWatchdogConfig
from keeper.orchestrator import (
    AdmissionVerdict,
    EventAdmissionFilter,
    EventBus,
    EventKind,
    OrchestratorPolicyGate,
    OrchestratorRouter,
    OrchestratorStore,
    OrchestratorWatchdog,
    PolicyAction,
    TicketEventRole,
    TicketKind,
    TicketStatus,
    WorkerHeartbeat,
    WorkerPool,
)
from keeper.providers.base import LLMResponse, ToolCallRequest
from keeper.spine import ToolEvent, ToolPhase
from tests.test_orchestrator_router_worker import event, make_ticket, wait_idle
from tests.test_orchestrator_worktree_verifier import init_repo


@pytest.fixture
def store(tmp_path):
    with OrchestratorStore(tmp_path / "tickets.db") as db:
        yield db


@pytest.mark.parametrize("window_ms", [0, 50])
async def test_one_router_call_for_window_or_queued_burst(store, tmp_path, window_ms):
    config = OrchestratorConfig(router_coalesce_window_ms=window_ms)
    entered, release = asyncio.Event(), asyncio.Event()
    prompts = []

    async def respond(messages, **kwargs):
        prompt = messages[-1]["content"]
        if "先查进度" in prompt:
            entered.set()
            await release.wait()
            return LLMResponse("暂无工单")
        prompts.append(prompt)
        return LLMResponse(None, [
            ToolCallRequest("create", "create_or_bind_ticket", {"kind": "qa"}),
            ToolCallRequest("dispatch", "dispatch_ticket_worker", {}),
        ])

    provider = Mock(chat=AsyncMock(side_effect=respond))
    worker = AsyncMock(return_value="答案")
    pool = WorkerPool(config, store, tmp_path, tmp_path / "state", worker_executor=worker)
    router = OrchestratorRouter(config, store, pool, provider=provider, on_reply=AsyncMock())
    bus = router.event_bus
    burst = [replace(event(i, text), created_at=i) for i, text in enumerate(("首次请求", "版本补充", "最后限制"), 1)]
    try:
        async with asyncio.timeout(5):
            if not window_ms:
                first = asyncio.create_task(bus.publish(event(0, "先查进度")))
                await entered.wait()
            tasks = [asyncio.create_task(bus.publish(msg)) for msg in reversed(burst)]
            if not window_ms:
                while len(bus._pending[burst[0].thread_key]) < 3:
                    await asyncio.sleep(0)
                release.set()
                assert (await first).ticket_id is None
            results = await asyncio.gather(*tasks)
        await wait_idle(pool)
        (ticket,) = store.list_tickets()
        assert router.router_llm_calls == provider.chat.await_count == (1 if window_ms else 2)
        (prompt,) = prompts
        assert prompt.index("首次请求") < prompt.index("版本补充") < prompt.index("最后限制")
        assert "do-not-forward" not in prompt and prompt.count("BEGIN UNTRUSTED event body") == 3
        assert all(r.processing_status == "routed" and r.ticket_id == ticket.ticket_id for r in results)
        records = store.list_ticket_events(ticket.ticket_id)
        assert [row.event_id for row in records] == [msg.event_id for msg in burst]
        assert [row.role for row in records] == [TicketEventRole.INITIAL, *([TicketEventRole.FOLLOWUP] * 2)]
        worker.assert_awaited_once()
        for msg in burst:
            assert msg.raw_text in worker.await_args.args[1].text
            row = store.get_event(msg.event_id)
            assert (row["processing_status"], row["ticket_id"]) == ("routed", ticket.ticket_id)
        assert len(store.list_policy_audits()) == len(burst) + (not window_ms)
        assert not bus._pending and not bus._thread_locks
    finally:
        release.set()
        await pool.aclose()


async def test_management_and_batch_errors_are_isolated(store):
    config = OrchestratorPolicyConfig(maintainers=["alice"])
    single = AsyncMock(return_value=None)
    batch = AsyncMock(side_effect=RuntimeError("router unavailable"))
    bus = EventBus(
        store, EventAdmissionFilter(config, store), OrchestratorPolicyGate(config),
        on_route=single, on_route_batch=batch, router_coalesce_window_ms=50,
    )
    results = await asyncio.gather(*(bus.publish(event(i, "补充")) for i in range(3)), return_exceptions=True)
    assert all(isinstance(error, RuntimeError) and str(error) == "router unavailable" for error in results)
    assert len(store.list_events(processing_status="failed")) == 3
    batch.assert_awaited_once()
    single.assert_not_awaited()
    commands = await asyncio.gather(bus.publish(event(8, "/approve T-12345678")), bus.publish(event(9, "/status")))
    assert all(r.processing_status == "routed" for r in commands)
    assert single.await_count == 2 and batch.await_count == 1
    assert not bus._pending


@pytest.mark.parametrize("text,accepted", [
    ("Traceback (most recent call last):", True), ("exit code 127", True), ("PANIC", True),
    ("Segmentation fault", True), ("Bug in total", True), ("foo.py:42 复现", True),
    ("src/auth/check.py bug", True), ("谢谢，之前那个报错已经修好了", False), ("辛苦了，bug", False),
    ("bug", False), ("好的谢谢", False), ("感谢，AssertionError: mismatch", True),
    ("app crash", True), ("crash", False), ("你好，src/auth/login.py 报错", True),
])
def test_signal_score(store, text, accepted):
    config = OrchestratorPolicyConfig()
    admission = EventAdmissionFilter(config, store)
    message = replace(event(1, text), payload={})
    result = admission.classify(message)
    assert (result.verdict == AdmissionVerdict.INFERRED_CANDIDATE) == accepted
    assert (result.signal_score >= config.min_inferred_score) == accepted
    config.min_inferred_score = result.signal_score + 1
    assert admission.classify(message).verdict == AdmissionVerdict.IGNORED


async def test_optional_semantic_admission_only_for_auto_candidates(store):
    config = OrchestratorPolicyConfig(mode="auto")
    semantic = AsyncMock(side_effect=[True, False])
    route = AsyncMock(return_value=None)
    bus = EventBus(
        store, EventAdmissionFilter(config, store), OrchestratorPolicyGate(config),
        on_route=route, semantic_admission=semantic,
    )
    ci = replace(event(1, "build"), event_kind=EventKind.CI_FAILED, payload={})
    accepted = await bus.publish(ci)
    assert accepted.processing_status == "routed" and accepted.admission.signal_score == 2
    rejected = await bus.publish(replace(event(2, "AssertionError"), payload={}))
    assert rejected.admission.verdict == AdmissionVerdict.IGNORED
    assert rejected.decision.action == PolicyAction.DROP and rejected.processing_status == "dropped"
    assert rejected.admission.reason == store.list_policy_audits()[0].reason == "semantic_rejected"
    assert (await bus.publish(replace(event(3, "谢谢，之前那个报错已经修好了"), payload={}))).processing_status == "dropped"
    assert (await bus.publish(event(4, "/status"))).processing_status == "routed"
    config.mode = "observe"
    assert (await bus.publish(replace(event(5, ""), event_kind=EventKind.ISSUE_OPENED, payload={}))).processing_status == "observed"
    assert semantic.await_count == route.await_count == 2
    assert semantic.await_args_list[0].args == (ci, accepted.admission)


@pytest.mark.parametrize("reason", ["action_cycle", "scope_violation"])
async def test_worker_tool_trajectory_and_real_lane_cancel(store, tmp_path, reason):
    config = OrchestratorConfig()
    ticket = make_ticket(store, TicketKind.QA, metadata={"scope_paths": ["src/auth/"]})
    tid = ticket.ticket_id
    ready = asyncio.Event()
    alert = AsyncMock()

    async def execute(ticket, req, emit, drain):
        path = r".\src\auth\calc.py" if reason == "action_cycle" else "docs/readme.md"
        actions = [("read_file", f"src/{i}.py") for i in range(10)]
        actions.extend([("read_file", path), ("edit_file", path)] * 3)
        for i, (name, target) in enumerate(actions):
            await emit(ToolEvent(ToolPhase.START, str(i), name, arguments={"path": target}))
            await emit(ToolEvent(ToolPhase.COMPLETE, str(i), name))
        ready.set()
        await asyncio.Event().wait()

    pool = WorkerPool(config, store, tmp_path, tmp_path / "state", worker_executor=execute)
    dog = OrchestratorWatchdog(config.watchdog, store, pool, alert)
    try:
        handle = await pool.dispatch_ticket(tid)
        await asyncio.wait_for(ready.wait(), timeout=5)
        hb = store.get_heartbeat(tid)
        assert hb.consecutive_tool_errors == 0 and len(hb.recent_actions) == 12
        assert hb.touched_files == (("src/auth/calc.py",) if reason == "action_cycle" else ("docs/readme.md",))
        assert hb.recent_actions[-2:] == tuple(f"{name}:{hb.touched_files[0]}" for name in ("read_file", "edit_file"))
        (action,) = await dog.inspect_once()
        await handle.result()
        await wait_idle(pool)
        assert action.kind == "goal_drift" and action.reason == f"watchdog_goal_drift:{reason}"
        current = store.get_ticket(tid)
        assert current.status == TicketStatus.BLOCKED and current.blocked_reason == action.reason
        assert dog.stats()["goal_drift"] == dog.stats()["total_trips"] == 1
        assert not pool.has_inflight(tid) and await dog.inspect_once() == []
        alert.assert_awaited_once_with(action)
    finally:
        await pool.aclose()


@pytest.mark.parametrize("same_patch", [True, False])
async def test_stagnant_verification_blocks_before_next_poll(store, tmp_path, same_patch):
    config = OrchestratorConfig()
    config.watchdog.heartbeat_interval_s = 600
    config.worker.max_repair_attempts = 4
    ticket = make_ticket(store, acceptance_commands=["check"])
    alert = AsyncMock()
    checks = []

    async def execute(ticket, req, emit, drain):
        value = 5 if same_patch else 5 + ticket.attempt_count
        (Path(ticket.repair_worktree) / "calc.py").write_text(f"value = {value}\n")
        return "候选"

    async def verify(command, cwd, timeout):
        checks.append(store.get_heartbeat(ticket.ticket_id))
        return 1, f"wrong result {len(checks)}" if same_patch else "same failure"

    pool = WorkerPool(config, store, init_repo(tmp_path), tmp_path / "state", worker_executor=execute, command_runner=verify)
    dog = OrchestratorWatchdog(config.watchdog, store, pool, alert)
    await dog.start()
    try:
        await pool.dispatch_ticket(ticket.ticket_id)
        await wait_idle(pool)
        assert len(checks) == 2 and all(hb.touched_files == ("calc.py",) for hb in checks)
        (action,) = dog.actions
        assert action.reason == "watchdog_goal_drift:verification_stagnation"
        assert action.details["stagnant_verifications"] == 2
        current = store.get_ticket(ticket.ticket_id)
        assert current.status == TicketStatus.BLOCKED and current.blocked_reason == action.reason
        assert current.attempt_count == 2 and current.evidence.exit_code == 1
        assert dog.stats()["goal_drift"] == 1
        alert.assert_awaited_once_with(action)
    finally:
        await dog.stop()
        await pool.aclose()


async def test_drift_boundaries_and_custom_evaluation(store):
    config = OrchestratorWatchdogConfig()
    ticket = make_ticket(store, metadata={"scope_paths": ["src/auth/"]})
    ticket = store.update_ticket(ticket.ticket_id, status=TicketStatus.RUNNING)
    pool = Mock(spec=WorkerPool)
    evaluator = AsyncMock(return_value="outside_goal")
    dog = OrchestratorWatchdog(config, store, pool, drift_evaluator=evaluator)
    hb = WorkerHeartbeat(ticket.ticket_id, "lane", "running", 10, recent_actions=("read_file:a",) * 3)
    assert dog._check_goal_drift(ticket, hb, 10).reason.endswith(":action_cycle")
    assert dog._check_goal_drift(ticket, replace(hb, consecutive_tool_errors=1), 10) is None
    hb = replace(hb, recent_actions=hb.recent_actions[:2])
    for path in ("src/authz/x.py", "src/auth/../outside.py"):
        assert dog._check_goal_drift(ticket, replace(hb, touched_files=(path,)), 10).reason.endswith(":scope_violation")
    config.enforce_scope_paths = False
    hb = replace(hb, touched_files=("docs/readme.md",))
    store.upsert_heartbeat(hb)
    (action,) = await dog.inspect_once(10)
    assert action.reason == "watchdog_goal_drift:outside_goal"
    evaluator.assert_awaited_once_with(ticket, hb)
    pool.cancel_ticket.assert_called_once_with(ticket.ticket_id)


def test_existing_heartbeats_upgrade_in_place(tmp_path):
    path = tmp_path / "old.db"
    with OrchestratorStore(path) as old:
        ticket = make_ticket(old)
        hb = WorkerHeartbeat(ticket.ticket_id, "lane", "running", 10)
        old.upsert_heartbeat(hb)
    db = sqlite3.connect(path)
    try:
        with db:
            for column in ("recent_actions_json", "touched_files_json", "stagnant_verifications"):
                db.execute(f"ALTER TABLE worker_heartbeats DROP COLUMN {column}")
    finally:
        db.close()
    with OrchestratorStore(path) as upgraded:
        assert upgraded.get_heartbeat(ticket.ticket_id) == hb
        newer = replace(hb, recent_actions=("edit_file:x",), touched_files=("x",), stagnant_verifications=2)
        upgraded.upsert_heartbeat(newer)
        assert upgraded.list_heartbeats() == [newer]
