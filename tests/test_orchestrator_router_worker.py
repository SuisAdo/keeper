"""离线双层闭环。Router 走真实 ToolRegistry，Worker 走真实 Lane、AgentLoop 与 Git。"""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from keeper.agent.tools import ToolEffect
from keeper.call_efficiency import CallEfficiency, CallEfficiencyProvider
from keeper.config.keeper import OrchestratorConfig
from keeper.orchestrator import (
    EventAdmissionFilter,
    EventBus,
    EventKind,
    EventSourceKind,
    ForgeAdapter,
    ForgeIssueRef,
    ForgePRRef,
    OrchestratorPolicyGate,
    OrchestratorRouter,
    OrchestratorStore,
    TicketKind,
    TicketStatus,
    TriggerEvent,
    WorkerPool,
)
from keeper.providers.base import LLMProvider, LLMResponse, ToolCallRequest
from keeper.spine import BusyPolicy, Origin, ToolEvent, ToolPhase, TurnOutcome, Usage
from keeper.spine.delivery import DeliveryHub
from tests.test_orchestrator_worktree_verifier import check_clean, init_repo

TOOLS = {
    "create_or_bind_ticket": ToolEffect.WRITE,
    "dispatch_ticket_worker": ToolEffect.EXTERNAL,
    "query_tickets": ToolEffect.READ,
    "steer_or_cancel_worker": ToolEffect.WRITE,
    "stage_or_execute_forge_action": ToolEffect.EXTERNAL,
    "reply_to_source": ToolEffect.EXTERNAL,
}


def event(number: int, text: str, actor: str = "alice") -> TriggerEvent:
    return TriggerEvent(
        f"event-{number}",
        f"im:{number}",
        EventSourceKind.IM,
        EventKind.IM_MESSAGE,
        "im",
        "room",
        "im:room:topic",
        actor,
        raw_text=text,
        payload={"mentioned_bot": True, "secret": "do-not-forward"},
        message_id=str(number),
    )


class ScriptedProvider(LLMProvider):
    def __init__(self):
        super().__init__()
        self.started = asyncio.Event()
        self.proceed = asyncio.Event()
        self.router_inputs = []
        self.worker_inputs = []
        self.writes = 0

    def get_default_model(self):
        return "deepseek-v4-flash"

    async def chat(self, messages, tools=None, model=None, **kwargs):
        names = {tool["function"]["name"] for tool in tools}
        if model == "router":
            assert names == TOOLS.keys()
            self.router_inputs.append(str(messages))
            if messages[-1]["role"] == "user":
                return LLMResponse(
                    None,
                    [
                        ToolCallRequest("create", "create_or_bind_ticket", {"kind": "code_fix", "title": "Fix calc"}),
                    ],
                )
            ticket_id = re.search(r"T-[0-9a-f]{8}", messages[-1]["content"])[0]
            return LLMResponse(
                None,
                [
                    ToolCallRequest("dispatch", "dispatch_ticket_worker", {"ticket_id": ticket_id}),
                    ToolCallRequest("reply", "reply_to_source", {"text": f"已派发 {ticket_id}"}),
                ],
            )
        assert model == self.get_default_model()
        self.worker_inputs.append(str(messages))
        usage = {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}
        if not self.writes:
            self.started.set()
            await self.proceed.wait()
            self.writes += 1
            return LLMResponse(
                None,
                [
                    ToolCallRequest("write", "write_file", {"path": "calc.py", "content": "value = 42\n"}),
                ],
                usage=usage,
            )
        return LLMResponse("已修复计算结果", usage=usage)


@pytest.fixture
def config():
    cfg = OrchestratorConfig(router_model="router")
    cfg.policy.maintainers = ["alice"]
    cfg.worker.acceptance_commands = ["python check.py"]
    return cfg


@pytest.fixture
def store(tmp_path):
    with OrchestratorStore(tmp_path / "state" / "tickets.db") as store:
        yield store


def make_ticket(store, kind=TicketKind.CODE_FIX, **kwargs):
    return store.create_ticket(
        kind=kind,
        goal="修复结果",
        title="calc",
        source_channel="im",
        source_chat_id="room",
        source_thread_key="im:room:topic",
        requester_id="alice",
        **kwargs,
    )


def make_bus(router):
    policy = router.config.policy
    return EventBus(
        router.store,
        EventAdmissionFilter(policy, router.store),
        OrchestratorPolicyGate(policy),
        on_route=router.handle_event,
        on_direct_worker=router.handle_direct_worker,
    )


async def wait_idle(pool):
    async with asyncio.timeout(20):
        while pool.active_ticket_ids():
            await asyncio.sleep(0.01)


async def test_fix_inject_wake_and_approve_with_real_agent_loop(config, store, tmp_path, monkeypatch):
    # 避免新环境中 tiktoken 首次加载词表触发下载。
    monkeypatch.setattr("keeper.utils.helpers.tiktoken.get_encoding", lambda name: str)
    provider = ScriptedProvider()
    replies = AsyncMock()
    config.forge.repo = "example/calc"
    forge = AsyncMock(spec=ForgeAdapter)
    forge.create_pull_request.return_value = ForgePRRef(config.forge.repo, 7, "https://example.org/pr/7")
    pool = WorkerPool(config, store, init_repo(tmp_path), tmp_path / "state", provider=provider)
    router = OrchestratorRouter(config, store, pool, on_reply=replies, forge_adapter=forge)
    bus = make_bus(router)
    try:
        assert set(router.tools.tool_names) == TOOLS.keys()
        for name, effect in TOOLS.items():
            cap = router.tools.get(name).capability
            assert cap.effect is effect and cap.concurrency_safe == (effect == ToolEffect.READ)
        assert (await router.tools.execute("exec", {"command": "forbidden"})).failed
        first = event(1, "/fix calculate the answer")
        result = await bus.publish(first)
        tid = result.ticket_id
        assert result.processing_status == "routed" and tid
        ticket = store.get_ticket(tid)
        assert store.find_active_subscription(first.thread_key).ticket_id == tid
        assert ticket.worker_session_key == f"worker:{tid}"
        assert ticket.base_sha and Path(ticket.repair_worktree).name == "repair"
        assert "BEGIN UNTRUSTED event body" in provider.router_inputs[0]
        assert "do-not-forward" not in provider.router_inputs[0]
        assert router.router_llm_calls == 2
        await asyncio.wait_for(provider.started.wait(), timeout=10)
        assert pool.has_inflight(tid)
        assert store.get_ticket(tid).status == TicketStatus.RUNNING
        assert store.get_heartbeat(tid).phase == "running"
        followup = await bus.publish(event(2, "include injected detail", actor="bob"))
        assert followup.processing_status == "bypassed" and followup.ticket_id == tid
        provider.proceed.set()
        await wait_idle(pool)
        assert len(provider.worker_inputs) == 2
        assert "include injected detail" not in provider.worker_inputs[0]
        assert "include injected detail" in provider.worker_inputs[1]
        assert "BEGIN UNTRUSTED event body" in provider.worker_inputs[1]
        assert "do-not-forward" not in provider.worker_inputs[1]
        assert router.router_llm_calls == 2
        candidate = store.get_ticket(tid)
        assert candidate.status == TicketStatus.CANDIDATE_READY
        assert candidate.evidence.exit_code == 0 and candidate.evidence.changed_files == ("calc.py",)
        assert candidate.evidence.total_tokens == candidate.total_tokens == 240
        assert candidate.cost_usd > 0
        assert store.get_heartbeat(tid).last_tool_name == "write_file"
        assert pool.session_manager.peek(ticket.worker_session_key).messages
        source, text = replies.await_args.args
        assert source == first
        assert f"/approve {tid}" in text and "calc.py" in text and "exit=0" in text
        assert "candidate.patch" in text and "cost_usd" in text
        assert "Successfully wrote" not in text and "passed" not in text
        check_clean(pool.worktree_manager)
        forge.create_pull_request.assert_not_awaited()

        idle = await bus.publish(event(3, "review once more"))
        assert idle.processing_status == "bypassed"
        await wait_idle(pool)
        assert "review once more" in provider.worker_inputs[-1]
        assert "已修复计算结果" in provider.worker_inputs[-1]
        assert store.get_ticket(tid).total_tokens == 360
        assert (await bus.publish(event(4, f"/approve {tid}", actor="bob"))).processing_status == "denied"
        forge.create_pull_request.assert_not_awaited()
        await asyncio.gather(*(bus.publish(event(i, f"/approve {tid}")) for i in (5, 6)))
        assert store.get_ticket(tid).status == TicketStatus.APPROVED_DELIVERED
        assert store.get_ticket(tid).external_ref["number"] == 7
        assert store.find_active_subscription(first.thread_key) is None
        forge.create_pull_request.assert_awaited_once_with(
            config.forge.repo,
            "Fix calc",
            "已修复计算结果",
            f"keeper/{tid}",
            "main",
        )
        await bus.publish(event(7, "/tickets approved_delivered"))
        assert tid in replies.await_args.args[1] and "log_excerpt" not in replies.await_args.args[1]
        await bus.publish(event(8, "/status"))
        assert "共 1 个工单" in replies.await_args.args[1]
        assert len(provider.router_inputs) == router.router_llm_calls == 2
    finally:
        await pool.aclose()


@pytest.mark.parametrize("can_fix", [True, False])
async def test_retry_in_same_lane_until_success_or_exhausted(config, store, tmp_path, can_fix):
    requests = []
    receipt = AsyncMock()

    async def execute(ticket, req, emit, drain):
        requests.append(req)
        value = 42 if can_fix and ticket.attempt_count else 5
        (Path(ticket.repair_worktree) / "calc.py").write_text(f"value = {value}\n")
        return TurnOutcome(Usage(8, 2, 10), True)

    config.worker.acceptance_commands = ["must-not-run"]
    ticket = make_ticket(store, acceptance_commands=["python check.py"])
    pool = WorkerPool(
        config, store, init_repo(tmp_path), tmp_path / "state", worker_executor=execute, on_receipt=receipt
    )
    try:
        await pool.dispatch_ticket(ticket.ticket_id)
        await wait_idle(pool)
        current = store.get_ticket(ticket.ticket_id)
        assert len(requests) == 2
        assert all(req.origin is Origin.SUBAGENT and req.conversation == ticket.worker_session_key for req in requests)
        assert "BEGIN UNTRUSTED verifier output" in requests[1].text
        assert "wrong answer: 5" in requests[1].text
        assert current.attempt_count == (1 if can_fix else 2)
        assert current.total_tokens == current.evidence.total_tokens == 20
        expected = TicketStatus.CANDIDATE_READY if can_fix else TicketStatus.VERIFICATION_FAILED
        assert current.status == expected
        assert (current.evidence.exit_code == 0) == can_fix
        receipt.assert_awaited_once()
        assert "Traceback" not in receipt.await_args.args[0].to_compact_text()
        check_clean(pool.worktree_manager)
    finally:
        await pool.aclose()


async def test_heartbeats_empty_patch_resume_and_cancel_during_verification(config, store, tmp_path):
    tid = make_ticket(store).ticket_id
    snapshots = []
    verifying = asyncio.Event()
    calls = 0

    async def execute(ticket, req, emit, drain):
        nonlocal calls
        calls += 1
        if calls == 1:
            for index, failed in enumerate([True, True, False]):
                await emit(ToolEvent(ToolPhase.START, str(index), "edit_file"))
                await emit(
                    ToolEvent(ToolPhase.COMPLETE, str(index), "edit_file", failed=failed, result_preview="x" * 90)
                )
                snapshots.append(store.get_heartbeat(tid))
        else:
            assert "try again" in req.text and req.busy == BusyPolicy.APPEND
            (Path(ticket.repair_worktree) / "calc.py").write_text("value = 13\n")
        return "done"

    async def verify(command, cwd, seconds):
        verifying.set()
        await asyncio.Event().wait()

    receipt = AsyncMock()
    pool = WorkerPool(
        config,
        store,
        init_repo(tmp_path),
        tmp_path / "state",
        worker_executor=execute,
        command_runner=verify,
        on_receipt=receipt,
    )
    try:
        await (await pool.dispatch_ticket(tid)).result()
        assert [hb.consecutive_tool_errors for hb in snapshots] == [1, 2, 0]
        assert snapshots[1].last_error_signature == "edit_file:" + "x" * 80
        assert store.get_ticket(tid).status == TicketStatus.BLOCKED
        assert store.get_ticket(tid).blocked_reason == "empty_patch"
        handle = pool.resume_ticket(tid, "try again")
        await asyncio.wait_for(verifying.wait(), timeout=10)
        assert store.get_ticket(tid).status == TicketStatus.VERIFYING
        assert store.get_heartbeat(tid).phase == "verifying"
        assert pool.cancel_ticket(tid) == 1
        await handle.result()
        assert store.get_ticket(tid).status == TicketStatus.CANCELLED
        assert not pool.active_ticket_ids()
        assert calls == 2
        receipt.assert_awaited_once()
        check_clean(pool.worktree_manager)
    finally:
        await pool.aclose()


async def test_issue_draft_approval_rejection_and_no_model_self_approval(config, store, tmp_path):
    forge = AsyncMock(spec=ForgeAdapter)
    config.forge.repo = "example/calc"
    forge.create_issue.return_value = ForgeIssueRef(config.forge.repo, "I76", "https://example.org/issues/I76")
    provider = ScriptedProvider()
    provider.chat = AsyncMock(
        return_value=LLMResponse(
            None,
            [
                ToolCallRequest("create", "create_or_bind_ticket", {"title": "计算错误", "kind": "issue_draft"}),
                ToolCallRequest("run", "dispatch_ticket_worker", {}),
                ToolCallRequest("approve", "stage_or_execute_forge_action", {"approved": True}),
                ToolCallRequest("reply", "reply_to_source", {"text": "已提交草稿任务"}),
            ],
        )
    )
    pool = WorkerPool(config, store, tmp_path, tmp_path / "state", worker_executor=AsyncMock(return_value="复现步骤"))
    replies = AsyncMock()
    router = OrchestratorRouter(config, store, pool, provider=provider, forge_adapter=forge, on_reply=replies)
    bus = make_bus(router)
    try:
        tid = (await bus.publish(event(1, "/issue 计算错误"))).ticket_id
        await wait_idle(pool)
        assert store.get_ticket(tid).status == TicketStatus.CANDIDATE_READY
        assert store.get_ticket(tid).result_summary == "复现步骤"
        forge.create_issue.assert_not_awaited()
        await bus.publish(event(2, f"/approve {tid}"))
        forge.create_issue.assert_awaited_once_with("example/calc", "计算错误", "复现步骤")
        assert store.get_ticket(tid).status == TicketStatus.APPROVED_DELIVERED

        other = (await bus.publish(event(3, "/issue 另一个问题"))).ticket_id
        await wait_idle(pool)
        await bus.publish(event(4, f"/reject {other}"))
        assert store.get_ticket(other).status == TicketStatus.CANCELLED
        assert store.get_ticket(other).blocked_reason == "rejected"
        assert router.router_llm_calls == 2
        forge.create_issue.assert_awaited_once()
    finally:
        await pool.aclose()


async def test_local_delivery_checks_verified_bytes(config, store, tmp_path):
    async def execute(ticket, req, emit, drain):
        (Path(ticket.repair_worktree) / "calc.py").write_text("value = 42\n")
        return "done"

    tid = make_ticket(store).ticket_id
    pool = WorkerPool(config, store, init_repo(tmp_path), tmp_path / "state", worker_executor=execute)
    router = OrchestratorRouter(config, store, pool, on_reply=AsyncMock())
    bus = make_bus(router)
    try:
        await (await pool.dispatch_ticket(tid)).result()
        patch = Path(store.get_ticket(tid).evidence.patch_path)
        data = patch.read_bytes()
        patch.write_bytes(data + b"unverified")
        await bus.publish(event(1, f"/approve {tid}"))
        assert store.get_ticket(tid).status == TicketStatus.CANDIDATE_READY
        patch.write_bytes(data)
        await bus.publish(event(2, f"/approve {tid}"))
        assert store.get_ticket(tid).status == TicketStatus.APPROVED_DELIVERED
        assert router.router_llm_calls == 0
    finally:
        await pool.aclose()


async def test_qa_lanes_cancel_queued_worker_and_shutdown_recovery(config, store, tmp_path):
    started = asyncio.Event()
    config.worker.max_concurrent = 1
    first, other = [make_ticket(store, TicketKind.QA) for _ in range(2)]

    async def execute(ticket, req, emit, drain):
        assert ticket.ticket_id == first.ticket_id
        started.set()
        await asyncio.Event().wait()

    pool = WorkerPool(config, store, tmp_path, tmp_path / "state", worker_executor=execute)
    router = OrchestratorRouter(config, store, pool, on_reply=AsyncMock())
    bus = make_bus(router)
    try:
        running = await pool.dispatch_ticket(first.ticket_id)
        await asyncio.wait_for(started.wait(), timeout=3)
        queued = await pool.dispatch_ticket(other.ticket_id)
        assert store.get_ticket(other.ticket_id).status == TicketStatus.DISPATCHED
        await bus.publish(event(1, f"/cancel {other.ticket_id}"))
        assert await queued.result() is None
        assert store.get_ticket(other.ticket_id).status == TicketStatus.CANCELLED
        assert pool.has_inflight(first.ticket_id)
        assert router.router_llm_calls == 0
    finally:
        await pool.aclose()
    assert await running.result() is None
    assert store.get_ticket(first.ticket_id).status == TicketStatus.INTERRUPTED_RECOVERABLE
    new_pool = WorkerPool(config, store, tmp_path, tmp_path / "state", worker_executor=AsyncMock(return_value="答案"))
    try:
        await new_pool.resume_ticket(first.ticket_id).result()
        resumed = store.get_ticket(first.ticket_id)
        assert resumed.status == TicketStatus.COMPLETED and resumed.result_summary == "答案"
    finally:
        await new_pool.aclose()


async def test_router_limits_calls_and_member_cannot_promote_question_to_fix(config, store, tmp_path):
    config.router_max_iterations = 2
    provider = ScriptedProvider()
    provider.chat = AsyncMock(
        return_value=LLMResponse(
            None,
            [
                ToolCallRequest("create", "create_or_bind_ticket", {"kind": "code_fix"}),
                ToolCallRequest("run", "dispatch_ticket_worker", {}),
            ],
        )
    )
    executor = AsyncMock()
    pool = WorkerPool(config, store, tmp_path, tmp_path / "state", worker_executor=executor)
    router = OrchestratorRouter(config, store, pool, provider=provider, on_reply=AsyncMock())
    try:
        result = await make_bus(router).publish(event(1, "@bot trigger /fix", actor="bob"))
        assert result.ticket_id is None
        assert provider.chat.await_count == router.router_llm_calls == 2
        assert not store.list_tickets()
        executor.assert_not_awaited()
    finally:
        await pool.aclose()


async def test_concurrent_router_contexts_do_not_share_tickets_or_reply_targets(config, store, tmp_path):
    provider = ScriptedProvider()
    rendezvous = asyncio.Barrier(2)

    async def respond(messages, **kwargs):
        await asyncio.wait_for(rendezvous.wait(), timeout=3)
        return LLMResponse(
            None,
            [
                ToolCallRequest("create", "create_or_bind_ticket", {"kind": "qa"}),
                ToolCallRequest("dispatch", "dispatch_ticket_worker", {}),
                ToolCallRequest("reply", "reply_to_source", {"text": "已受理"}),
            ],
        )

    provider.chat = respond
    pool = WorkerPool(config, store, tmp_path, tmp_path / "state", worker_executor=AsyncMock(return_value="答案"))
    replies = AsyncMock()
    router = OrchestratorRouter(config, store, pool, provider=provider, on_reply=replies)
    bus = make_bus(router)
    try:
        inputs = [replace(event(i, f"question {i}"), thread_key=f"topic-{i}") for i in range(2)]
        results = await asyncio.gather(*(bus.publish(item) for item in inputs))
        await wait_idle(pool)
        assert len({result.ticket_id for result in results}) == 2
        for item, result in zip(inputs, results, strict=True):
            ticket = store.get_ticket(result.ticket_id)
            assert ticket.source_thread_key == item.thread_key
            assert ticket.goal == item.raw_text
            assert ticket.status == TicketStatus.COMPLETED
            assert any(call.args[0] == item and ticket.ticket_id in call.args[1] for call in replies.await_args_list)
    finally:
        await pool.aclose()


async def test_shared_accounting_is_scoped_to_each_worker_when_tracing_disabled(config, store, tmp_path, monkeypatch):
    monkeypatch.setattr("keeper.tracing.config.enabled", lambda: False)
    barrier = asyncio.Barrier(2)
    tickets = [make_ticket(store, TicketKind.QA) for _ in range(2)]
    delegate = ScriptedProvider()

    async def respond(messages, **kwargs):
        tokens = messages[-1]["content"]
        return LLMResponse("answer", usage={"prompt_tokens": int(tokens), "completion_tokens": 1})

    delegate.chat = respond
    efficiency = CallEfficiency(persist=False, telemetry_dir=tmp_path)
    provider = CallEfficiencyProvider(delegate, efficiency)

    async def execute(ticket, req, emit, drain):
        count = 10 if ticket.ticket_id == tickets[0].ticket_id else 20
        for _ in range(2):
            await asyncio.wait_for(barrier.wait(), timeout=5)
            await provider.chat_with_retry(messages=[{"role": "user", "content": str(count)}])
        return "ok"

    pool = WorkerPool(config, store, tmp_path, tmp_path / "state", provider=provider, worker_executor=execute)
    try:
        handles = [await pool.dispatch_ticket(ticket.ticket_id) for ticket in tickets]
        await asyncio.gather(*(handle.result() for handle in handles))
        assert [store.get_ticket(ticket.ticket_id).total_tokens for ticket in tickets] == [22, 42]
        assert all(store.get_ticket(ticket.ticket_id).cost_usd > 0 for ticket in tickets)
    finally:
        await pool.aclose()
        efficiency.close()


async def test_worker_failure_is_compressed_and_routed_through_delivery_hub(config, store, tmp_path):
    executor = AsyncMock(side_effect=RuntimeError("sensitive worker logs" * 500))
    hub = AsyncMock(spec=DeliveryHub)
    pool = WorkerPool(config, store, tmp_path, tmp_path / "state", worker_executor=executor)
    router = OrchestratorRouter(config, store, pool, delivery_hub=hub)
    original = replace(event(1, "question"), reply_to_chat_id="reply-room")
    store.record_inbound_event(original)
    ticket = make_ticket(store, TicketKind.QA, metadata={"event_id": original.event_id})
    try:
        assert await (await pool.dispatch_ticket(ticket.ticket_id)).result() is None
        assert store.get_ticket(ticket.ticket_id).status == TicketStatus.BLOCKED
        hub.post.assert_awaited_once()
        reply = hub.post.await_args.args[0]
        assert reply.source.chat_id == "reply-room" and reply.reply_to == original.message_id
        assert reply.conversation_id == original.thread_key
        assert "worker_error" in reply.content and "sensitive worker logs" not in reply.content
        assert router.router_llm_calls == 0
    finally:
        await pool.aclose()
