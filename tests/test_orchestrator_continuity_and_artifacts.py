"""脚本只替代模型和远端 Forge，覆盖真实服务、订阅、Worker Lane 和会话持久化。"""

from __future__ import annotations

import asyncio
import hashlib
from contextlib import asynccontextmanager
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from keeper.config.keeper import KeeperConfig
from keeper.config.paths import RuntimePaths
from keeper.orchestrator import (
    EventKind,
    EventSourceKind,
    ForgeAdapter,
    ForgeIssueRef,
    KeeperService,
    OrchestratorStore,
    ReceiptKind,
    TicketEventRole,
    TicketEventState,
    TicketKind,
    TicketStatus,
    TriggerEvent,
    WorkerCompletionReceipt,
)
from keeper.providers.base import LLMProvider, LLMResponse, ToolCallRequest
from tests.test_orchestrator_router_worker import make_ticket, wait_idle
from tests.test_orchestrator_worktree_verifier import init_repo

GOAL = "飞书扫码登录后页面白屏"
LIMIT = "仅限指定浏览器构建版本 132.0.6834.83"


def event(index: int, text: str) -> TriggerEvent:
    return TriggerEvent(
        f"evt-{index}",
        f"feishu:{index}",
        EventSourceKind.IM,
        EventKind.IM_MESSAGE,
        "feishu",
        "group",
        "feishu:group:thread",
        "maintainer",
        raw_text=text,
        payload={"mentioned_bot": True},
        message_id=str(index),
    )


def manage(**params) -> LLMResponse:
    return LLMResponse(None, [ToolCallRequest("context", "manage_ticket_context", params)])


class ScriptedProvider(LLMProvider):
    def __init__(self, *steps, block_at=None):
        super().__init__()
        self.steps = iter(steps)
        self.calls = []
        self.started = asyncio.Event()
        self.proceed = asyncio.Event()
        self.block_at = block_at

    def get_default_model(self):
        return "worker"

    async def chat(self, messages, tools=None, model=None, **kwargs):
        if model == "router":
            return LLMResponse(
                None,
                [
                    ToolCallRequest("create", "create_or_bind_ticket", {"title": GOAL}),
                    ToolCallRequest("dispatch", "dispatch_ticket_worker", {}),
                    ToolCallRequest("reply", "reply_to_source", {"text": "已派发"}),
                ],
            )
        assert "manage_ticket_context" in {tool["function"]["name"] for tool in tools}
        self.calls.append(deepcopy(messages))
        if len(self.calls) == self.block_at:
            self.started.set()
            await self.proceed.wait()
        step = next(self.steps)
        return step if isinstance(step, LLMResponse) else LLMResponse(step)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr("keeper.utils.helpers.tiktoken.get_encoding", lambda name: str)


@asynccontextmanager
async def running(tmp_path, provider, *, iterations=8):
    config = KeeperConfig()
    cfg = config.orchestrator
    cfg.policy.maintainers = ["maintainer"]
    cfg.router_model = "router"
    cfg.worker.model = "worker"
    cfg.worker.max_iterations = iterations
    cfg.forge.repo = "example/web"
    cfg.webhook.enabled = False
    paths = RuntimePaths(tmp_path, tmp_path / ".keeper")
    service = KeeperService.build(config.base, config, paths, provider)
    service.router.on_reply = AsyncMock()
    service.worker_pool.on_receipt = AsyncMock(wraps=service.router.handle_worker_receipt)
    await service.start()
    try:
        yield service
    finally:
        await service.stop()


async def publish(service, index, text):
    result = await service.event_bus.publish(event(index, text))
    assert result.processing_status == ("routed" if index == 1 else "bypassed")
    await wait_idle(service.worker_pool)
    return result.ticket_id


def replies(service):
    return [call.args[1] for call in service.router.on_reply.await_args_list]


async def test_three_feishu_turns_keep_user_and_assistant_history(tmp_path):
    provider = ScriptedProvider("初稿", "第二轮草稿的唯一标记", "详细复现步骤")
    async with running(tmp_path, provider) as service:
        tid = await publish(service, 1, f"/issue {GOAL}")
        assert await publish(service, 2, LIMIT) == tid
        assert await publish(service, 3, "把复现步骤写详细一些") == tid
        assert service.router.router_llm_calls == 1 and len(provider.calls) == 3
        messages = provider.calls[2]
        assert any(m["role"] == "assistant" and m["content"] == "第二轮草稿的唯一标记" for m in messages)
        assert GOAL in messages[-1]["content"] and LIMIT in messages[-1]["content"]
        assert "把复现步骤写详细一些" in messages[-1]["content"]
        session = service.worker_pool.session_manager.peek(f"worker:{tid}")
        assert [m["role"] for m in session.messages] == ["user", "assistant"] * 3
        records = service.store.list_ticket_events(tid)
        assert [r.event_id for r in records] == ["evt-1", "evt-2", "evt-3"]
        assert [r.role for r in records] == [
            TicketEventRole.INITIAL,
            TicketEventRole.FOLLOWUP,
            TicketEventRole.FOLLOWUP,
        ]
        assert all(r.state == TicketEventState.PROCESSED and r.actor_id == "maintainer" for r in records)


async def test_supersede_and_replay_read_and_delivered_after_crash(tmp_path):
    provider = ScriptedProvider(
        "初稿", "已限定构建版本", manage(supersede_event_ids=["evt-2"]), "取消版本限定", "第四版"
    )
    async with running(tmp_path, provider) as service:
        tid = await publish(service, 1, f"/issue {GOAL}")
        await publish(service, 2, LIMIT)
        await publish(service, 3, "撤销上条限制，所有版本均可")
        await publish(service, 4, "补充影响范围")
        current = provider.calls[-1][-1]["content"]
        assert LIMIT not in current and "[event_id=evt-2]" not in current
        assert "[event_id=evt-3]" in current and "所有版本均可" in current
        record = service.store.list_ticket_events(tid)[1]
        assert record.state == TicketEventState.SUPERSEDED and record.superseded_by == "evt-3"
        db = service.store.db_path
    # 模拟进程在第五条已读、第六条已入库时退出，没有执行 Worker 的取消清理。
    with OrchestratorStore(db) as store:
        store.update_ticket(tid, status=TicketStatus.RUNNING)
        store.append_ticket_event(tid, "evt-5", TicketEventRole.FOLLOWUP, "已读尚未完成", state=TicketEventState.READ)
        store.append_ticket_event(tid, "evt-6", TicketEventRole.FOLLOWUP, "排队尚未读取")
    replay = ScriptedProvider("恢复后的完整草稿")
    async with running(tmp_path, replay) as service:
        await wait_idle(service.worker_pool)
        assert len(replay.calls) == 1 and service.router.router_llm_calls == 0
        current = replay.calls[0][-1]["content"]
        pending = current.split("本轮新增待处理消息")[-1]
        assert pending.index("已读尚未完成") < pending.index("排队尚未读取")
        assert LIMIT not in current and "补充影响范围" in current
        assert not service.store.list_ticket_events(tid, states=[TicketEventState.READ, TicketEventState.DELIVERED])
        assert service.store.get_latest_artifact(tid).content_text == "恢复后的完整草稿"


@pytest.mark.parametrize("iterations", [8, 1])
async def test_late_qa_followup_during_final_model_call(tmp_path, iterations):
    provider = ScriptedProvider("过期的回答", "最终回答包括离线模式", block_at=1)
    async with running(tmp_path, provider, iterations=iterations) as service:
        tid = (await service.event_bus.publish(event(1, "如何使用？"))).ticket_id
        await asyncio.wait_for(provider.started.wait(), 5)
        result = await service.event_bus.publish(event(2, "请补充离线模式"))
        assert result.ticket_id == tid and result.processing_status == "bypassed"
        assert service.store.get_ticket(tid).status == TicketStatus.RUNNING
        assert [e.state for e in service.store.list_ticket_events(tid)] == [
            TicketEventState.READ,
            TicketEventState.DELIVERED,
        ]
        assert service.store.find_active_subscription(event(2, "").thread_key)
        provider.proceed.set()
        await wait_idle(service.worker_pool)
        assert len(provider.calls) == 2 and service.router.router_llm_calls == 1
        assert "请补充离线模式" in provider.calls[1][-1]["content"]
        assert provider.calls[1][-2]["content"] == "过期的回答"
        if iterations > 1:
            assert "本轮新增待处理消息" in provider.calls[1][-1]["content"]
            assert provider.calls[1][:-2] == provider.calls[0]
        assert service.store.get_ticket(tid).status == TicketStatus.COMPLETED
        assert all(e.state == TicketEventState.PROCESSED for e in service.store.list_ticket_events(tid))
        assert service.store.find_active_subscription(event(2, "").thread_key) is None
        assert [a.content_text for a in service.store.list_ticket_artifacts(tid)] == ["最终回答包括离线模式"]
        service.worker_pool.on_receipt.assert_awaited_once()
        assert service.worker_pool.on_receipt.await_args.args[0].receipt_kind == ReceiptKind.ANSWER_READY
        assert len(replies(service)) == 2 and "离线模式" in replies(service)[-1]


async def test_long_issue_is_delivered_byte_for_byte(tmp_path):
    body = "复现步骤\n" * 239 + "最后一行。"
    assert len(body) == 1200
    provider = ScriptedProvider(body)
    async with running(tmp_path, provider) as service:
        forge = AsyncMock(spec=ForgeAdapter)
        forge.create_issue.return_value = ForgeIssueRef("example/web", 42, "https://example.org/issues/42")
        service.router.forge = forge
        tid = await publish(service, 1, f"/issue {GOAL}")
        artifact = service.store.get_latest_artifact(tid)
        assert artifact.content_text == body and Path(artifact.content_path).read_bytes() == body.encode()
        assert Path(artifact.content_path).parent == tmp_path / ".keeper" / "orchestrator" / "artifacts" / tid
        assert artifact.sha256 == hashlib.sha256(body.encode()).hexdigest()
        assert service.store.get_ticket(tid).result_summary == artifact.summary == body[:560]
        await service.event_bus.publish(event(2, f"/approve {tid}"))
        forge.create_issue.assert_awaited_once_with("example/web", GOAL, body)
        assert service.store.get_ticket(tid).status == TicketStatus.APPROVED_DELIVERED


async def test_qa_pending_ledger_without_an_in_memory_wakeup(tmp_path):
    provider = ScriptedProvider("过期的回答", "收到遗漏的补充", block_at=1)
    async with running(tmp_path, provider) as service:
        tid = (await service.event_bus.publish(event(1, "如何使用？"))).ticket_id
        await asyncio.wait_for(provider.started.wait(), 5)
        # 仅持久化，没有对应的 INJECT 句柄，必须由 TurnEnded 补交 APPEND。
        service.store.append_ticket_event(tid, "late", TicketEventRole.FOLLOWUP, "仅在数据库中的追问")
        provider.proceed.set()
        await wait_idle(service.worker_pool)
        assert len(provider.calls) == 2 and "仅在数据库中的追问" in provider.calls[1][-1]["content"]
        assert service.store.get_ticket(tid).status == TicketStatus.COMPLETED
        service.worker_pool.on_receipt.assert_awaited_once()
        assert service.store.get_latest_artifact(tid).content_text == "收到遗漏的补充"


async def test_followups_during_verification_and_identical_patch(tmp_path):
    started, proceed = asyncio.Event(), asyncio.Event()

    async def verify(command, cwd, timeout):
        started.set()
        await proceed.wait()
        return 0, "passed"

    write = ToolCallRequest("write", "write_file", {"path": "calc.py", "content": "value = 42\n"})
    description = "补丁完整说明" * 200
    provider = ScriptedProvider(LLMResponse(None, [write]), "过期的说明", description, "收到")
    async with running(init_repo(tmp_path), provider) as service:
        service.worker_pool.command_runner = verify
        service.config.worker.acceptance_commands = ["check"]
        tid = (await service.event_bus.publish(event(1, "/fix 修复计算结果"))).ticket_id
        await asyncio.wait_for(started.wait(), 10)
        assert service.store.get_ticket(tid).status == TicketStatus.VERIFYING
        await service.event_bus.publish(event(2, "补充说明"))
        await service.event_bus.publish(event(3, "保留接口"))
        proceed.set()
        await wait_idle(service.worker_pool)
        assert len(provider.calls) == 3
        assert all(s in provider.calls[-1][-1]["content"] for s in ("补充说明", "保留接口"))
        service.worker_pool.on_receipt.assert_awaited_once()
        assert await publish(service, 4, "再检查一次") == tid
        assert sum("/approve" in reply for reply in replies(service)) == 1
        assert service.worker_pool.on_receipt.await_args.args[0].receipt_kind == ReceiptKind.ACKNOWLEDGED
        assert [a.content_text for a in service.store.list_ticket_artifacts(tid)] == [description]
        assert service.store.get_ticket(tid).status == TicketStatus.CANDIDATE_READY
        assert all(e.state == TicketEventState.PROCESSED for e in service.store.list_ticket_events(tid))


@pytest.mark.parametrize("ack", [["草稿一"], ["好的，已收到补充。"], [manage(response_mode="ack_only"), "我记住了。"]])
async def test_approve_once_per_version_and_clarify_without_approval(tmp_path, ack):
    provider = ScriptedProvider(
        "草稿一", *ack, "草稿二", manage(response_mode="clarify", question="使用哪个系统？"), "需要更多信息"
    )
    async with running(tmp_path, provider) as service:
        tid = await publish(service, 1, f"/issue {GOAL}")
        await publish(service, 2, LIMIT)
        assert sum("/approve" in r for r in replies(service)) == 1
        assert service.store.get_latest_artifact(tid).content_text == "草稿一"
        assert service.store.get_ticket(tid).status == TicketStatus.CANDIDATE_READY
        await publish(service, 3, "现在更新草稿")
        assert sum("/approve" in r for r in replies(service)) == 2
        await publish(service, 4, "还缺少什么？")
        assert replies(service)[-1] == "[Keeper] 使用哪个系统？"
        assert service.store.get_ticket(tid).status == TicketStatus.OPEN
        assert service.store.find_active_subscription(event(4, "").thread_key).ticket_id == tid
        assert [a.content_text for a in service.store.list_ticket_artifacts(tid)] == ["草稿一", "草稿二"]
        receipts = [call.args[0] for call in service.worker_pool.on_receipt.await_args_list]
        assert [r.receipt_kind for r in receipts] == [
            ReceiptKind.CANDIDATE_PRODUCED,
            ReceiptKind.ACKNOWLEDGED,
            ReceiptKind.CANDIDATE_PRODUCED,
            ReceiptKind.CLARIFICATION_NEEDED,
        ]
        assert [r.artifact_version for r in receipts] == [1, 1, 2, None]
        assert WorkerCompletionReceipt.from_dict(receipts[-1].to_dict()) == receipts[-1]


async def test_shutdown_restores_unfinished_read_and_startup_replays(tmp_path):
    provider = ScriptedProvider("初稿", "未完成", block_at=2)
    async with running(tmp_path, provider) as service:
        tid = await publish(service, 1, f"/issue {GOAL}")
        await service.event_bus.publish(event(2, LIMIT))
        await asyncio.wait_for(provider.started.wait(), 5)
        assert service.store.list_ticket_events(tid)[1].state == TicketEventState.READ
        db = service.store.db_path
    with OrchestratorStore(db) as store:
        assert store.list_ticket_events(tid)[1].state == TicketEventState.DELIVERED
    resumed = ScriptedProvider("完成")
    async with running(tmp_path, resumed) as service:
        await wait_idle(service.worker_pool)
        assert len(resumed.calls) == 1
        pending = resumed.calls[-1][-1]["content"].split("本轮新增待处理消息")[-1]
        assert LIMIT in pending
        assert all(e.state == TicketEventState.PROCESSED for e in service.store.list_ticket_events(tid))


async def test_two_connections_serialize_ledger_appends_and_content_versions(tmp_path):
    db = tmp_path / "store.db"
    with OrchestratorStore(db) as one, OrchestratorStore(db) as two:
        tid = make_ticket(one, TicketKind.ISSUE_DRAFT).ticket_id
        stores = [one, two] * 4
        await asyncio.gather(
            *(
                store.append_ticket_event_async(tid, str(i), TicketEventRole.FOLLOWUP, f"text {i}")
                for i, store in enumerate(stores)
            )
        )
        events = await one.list_ticket_events_async(tid)
        assert [e.seq for e in events] == list(range(1, 9))
        assert (
            await two.append_ticket_event_async(tid, events[0].event_id, TicketEventRole.GUIDANCE, "changed")
            == events[0]
        )
        (returned,) = await one.mark_ticket_events_state_async(
            tid, [events[0].event_id], TicketEventState.RETURNED, return_reason="other ticket", increment_reroute=True
        )
        assert returned.reroute_count == 1 and returned.return_reason == "other ticket"
        await two.supersede_ticket_events_async(tid, [events[1].event_id], superseded_by_event_id=events[2].event_id)
        assert await one.list_active_decisions_async(tid) == events[2:]
        assert await two.has_unprocessed_events_async(tid)
        path = tmp_path / "out"
        saved = await asyncio.gather(
            *(store.save_ticket_artifact_async(tid, "issue_draft", "正文\n", content_path=path) for store in stores)
        )
        assert sum(a.is_new_version for a in saved) == 1 and {a.version for a in saved} == {1}
        await one.save_ticket_artifact_async(tid, "issue_draft", "修改", content_path=path)
        await two.save_ticket_artifact_async(tid, "issue_draft", "正文\n", content_path=path)
        versions = await one.list_ticket_artifacts_async(tid)
        assert (await two.get_latest_artifact_async(tid)).version == 3
        assert [Path(a.content_path).read_bytes().decode() for a in versions] == ["正文\n", "修改", "正文\n"]
