"""真实 EventBus、Router 工具和 Worker Lane，只脚本化模型响应。"""

from __future__ import annotations

import asyncio
import json
from collections import deque
from copy import deepcopy
from dataclasses import replace

import pytest

from keeper.agent.tools import ToolEffect
from keeper.orchestrator import (
    AdmissionVerdict,
    EventKind,
    EventSourceKind,
    OrchestratorStore,
    PolicyAction,
    ReceiptKind,
    TicketEventRole,
    TicketEventState,
    TicketKind,
    TicketStatus,
)
from keeper.providers.base import LLMResponse, ToolCallRequest
from tests.test_orchestrator_continuity_and_artifacts import LIMIT, ScriptedProvider, event, publish, replies, running
from tests.test_orchestrator_router_worker import make_ticket, wait_idle

GOAL = "结账回归"
QUESTION = "文档站许可证是什么？"
REASON = "许可证问题与结账回归无关"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr("keeper.utils.helpers.tiktoken.get_encoding", lambda name: str)


def calls(*actions):
    return LLMResponse(None, [ToolCallRequest(str(i), name, args) for i, (name, args) in enumerate(actions)])


DISPATCH = ("dispatch_ticket_worker", {})
REPLY = ("reply_to_source", {"text": "已受理"})
ISSUE = calls(("create_or_bind_ticket", {"kind": "issue_draft"}), DISPATCH, REPLY)
QA = calls(("create_or_bind_ticket", {"kind": "qa", "preserve_subscription": True}), DISPATCH, REPLY)


def handoff(*ids):
    return calls(*[("return_event_to_router", {"event_id": eid, "reason": REASON}) for eid in ids])


class RoutingScript(ScriptedProvider):
    def __init__(self, *steps, block_at=None):
        super().__init__(*steps, block_at=block_at)
        self.routes = deque([ISSUE])
        self.router_inputs = []

    async def chat(self, messages, tools=None, model=None, **kwargs):
        names = {tool["function"]["name"] for tool in tools}
        if model == "router":
            assert not names.intersection({"write_file", "exec", "edit_file", "return_event_to_router"})
            self.router_inputs.append(deepcopy(messages))
            return self.routes.popleft()
        assert "return_event_to_router" in names
        return await super().chat(messages, tools, model, **kwargs)


@pytest.mark.parametrize("mode", ["observe", "auto"])
async def test_unrelated_followup_returns_once_without_displacing_candidate(tmp_path, mode):
    provider = RoutingScript(
        "结账回归初稿", handoff("evt-1", "foreign", "evt-2", "evt-2"), "已退回", "采用 MIT 许可证。", "补充后的草稿"
    )
    provider.routes.append(QA)
    async with running(tmp_path, provider) as service:
        service.config.policy.mode = mode
        store, pool = service.store, service.worker_pool
        first = await publish(service, 1, f"/issue {GOAL}")
        saved = store.get_latest_artifact(first)
        followup = replace(event(2, QUESTION), payload={})
        assert service.admission.classify(followup, exclude_ticket_id=first).reason == "rerouted_followup"
        result = await service.event_bus.publish(followup)
        assert result.processing_status == "bypassed" and result.ticket_id == first
        await wait_idle(pool)

        initial, returned = store.list_ticket_events(first)
        assert initial.state == TicketEventState.PROCESSED and initial.reroute_count == 0
        assert returned.state == TicketEventState.RETURNED and returned.reroute_count == 1
        assert returned.return_reason == REASON and store.list_active_decisions(first) == [initial]
        tool_outputs = [m["content"] for m in provider.calls[2] if m["role"] == "tool"]
        assert len(tool_outputs) == 4 and all("只能退回" in msg for msg in tool_outputs[:2])
        assert "直接答复或说明边界" in tool_outputs[-1]
        cap = pool._runner._loops[first].tools.get("return_event_to_router").capability
        assert cap.effect == ToolEffect.EXTERNAL and not cap.concurrency_safe
        assert store.get_ticket(first).status == TicketStatus.CANDIDATE_READY
        assert store.get_ticket(first).result_summary == saved.summary
        assert store.list_ticket_artifacts(first) == [saved]
        assert store.find_active_subscription(followup.thread_key).ticket_id == first
        assert pool.on_receipt.await_args_list[1].args[0].receipt_kind == ReceiptKind.EVENT_RETURNED

        inbox = store.get_event(followup.event_id)
        second = inbox["ticket_id"]
        assert second and second != first and inbox["processing_status"] == "routed"
        assert len(store.list_tickets()) == 2 and len(store.list_events()) == 2
        assert store.get_ticket(second).kind == TicketKind.QA
        assert store.get_ticket(second).status == TicketStatus.COMPLETED
        assert store.list_ticket_events(second)[0].reroute_count == 1
        assert store.list_ticket_links(second)[0]["link_mode"] == "owner"
        assert store.get_latest_artifact(second).content_text == "采用 MIT 许可证。"
        assert any("MIT" in reply for reply in replies(service))
        assert sum("/approve" in reply for reply in replies(service)) == 1
        assert not any("已退回" in reply for reply in replies(service))
        prompt = provider.router_inputs[-1][1]["content"]
        assert all(s in prompt for s in ("BEGIN UNTRUSTED router memory", first, GOAL, REASON, QUESTION))
        audits = [a for a in store.list_policy_audits() if a.event_id == followup.event_id]
        assert [a.admission_verdict for a in audits] == [
            AdmissionVerdict.EXPLICIT_COMMAND, AdmissionVerdict.SUBSCRIBED_THREAD
        ]
        assert [a.policy_action for a in audits] == [PolicyAction.ROUTE_TO_COORDINATOR, PolicyAction.DIRECT_TO_WORKER]
        assert (await service.event_bus.publish(followup)).duplicate
        assert (await service.event_bus.republish_returned_event("evt-2", from_ticket_id=first, reason=REASON)).duplicate
        assert await publish(service, 3, "补充结账的复现步骤") == first
        assert QUESTION not in provider.calls[-1][-1]["content"]
        assert store.get_latest_artifact(first).version == 2 and service.router.router_llm_calls == 2


@pytest.mark.parametrize("allow_qa", [False, True])
async def test_returned_member_cannot_promote_auto_keyword_to_fix(tmp_path, allow_qa):
    provider = RoutingScript("已有候选", handoff("evt-2"), "已退回")
    provider.routes.extend([
        calls(("create_or_bind_ticket", {"kind": "code_fix"}), DISPATCH),
        LLMResponse("需要维护者权限"),
    ])
    async with running(tmp_path, provider) as service:
        service.config.policy.mode = "auto"
        service.config.policy.allow_member_qa = allow_qa
        tid = await publish(service, 1, f"/issue {GOAL}")
        msg = replace(event(2, "另一个 bug，修一下代码并提交"), actor_id="stranger", payload={})
        assert (await service.event_bus.publish(msg)).ticket_id == tid
        await wait_idle(service.worker_pool)
        store = service.store
        row = store.get_event(msg.event_id)
        assert row["ticket_id"] is None
        assert row["admission_verdict"] == AdmissionVerdict.EXPLICIT_COMMAND
        assert row["processing_status"] == ("routed" if allow_qa else "denied")
        audit, direct = store.list_policy_audits(limit=2)
        assert direct.policy_action == PolicyAction.DIRECT_TO_WORKER
        assert audit.actor_id == direct.actor_id == "stranger"
        if allow_qa:
            assert "Maintainer required for /fix" in str(provider.router_inputs[-1])
        else:
            assert audit.policy_action == PolicyAction.DENY and audit.reason == "member_qa_disabled"
            assert service.router.router_llm_calls == 1
        assert len(store.list_tickets()) == 1 and len(provider.calls) == 3
        assert store.get_ticket(tid).status == TicketStatus.CANDIDATE_READY
        assert store.get_latest_artifact(tid).content_text == "已有候选"


def github(index, tid, actor, issue):
    return replace(
        event(index, f"请续接 {tid} 补充影响范围"),
        source_kind=EventSourceKind.FORGE_WEBHOOK,
        event_kind=EventKind.ISSUE_COMMENTED,
        channel="github",
        chat_id="example/web",
        thread_key=f"github:example/web#issue:{issue}",
        actor_id=actor,
        payload={},
    )


async def test_authorized_cross_source_continuation_and_read_only_reference(tmp_path):
    provider = RoutingScript("初稿", "已限定构建版本", "续接后的完整草稿", "背景说明")
    async with running(tmp_path, provider) as service:
        store = service.store
        tid = await publish(service, 1, f"/issue {GOAL}")
        await publish(service, 2, LIMIT)
        service.config.policy.maintainers.append("github-maintainer")
        continuation = github(3, tid, "github-maintainer", 8)
        attach = ("link_ticket_context", {"ticket_id": tid, "mode": "attach_thread"})
        provider.routes.append(calls(attach, DISPATCH, REPLY))
        result = await service.event_bus.publish(continuation)
        assert result.ticket_id == tid
        await wait_idle(service.worker_pool)
        assert service.router.tools.has("link_ticket_context")
        assert LIMIT in provider.router_inputs[-1][1]["content"]
        prompt = provider.calls[-1][-1]["content"]
        assert all(s in prompt for s in (GOAL, LIMIT, continuation.raw_text))
        assert store.list_ticket_events(tid)[-1].thread_key == continuation.thread_key
        owner, attached = store.list_ticket_links(tid)
        assert owner["link_mode"] == "owner" and attached["link_mode"] == "attached"
        assert attached["linked_by"] == "github-maintainer"
        assert set(store.list_ticket_subscriptions(tid)) == {owner["thread_key"], continuation.thread_key}
        assert await store.is_thread_authorized_for_ticket_async(tid, "github", "example/web", continuation.thread_key)
        assert not store.is_thread_authorized_for_ticket(tid, "github", "different", continuation.thread_key)
        (row,) = json.loads(await service.router.query_tickets(ticket_id=tid))
        assert row["goal"] == GOAL and row["latest_artifact_version"] == 3
        assert row["source_thread_key"] == owner["thread_key"] and continuation.thread_key in row["linked_threads"]
        assert LIMIT in row["active_constraints"]

        stranger = github(4, tid, "stranger", 9)
        original_events = store.list_ticket_events(tid)
        provider.routes.extend([
            calls(attach, ("link_ticket_context", {"ticket_id": tid}), ("dispatch_ticket_worker", {"ticket_id": tid})),
            QA,
        ])
        reference = await service.event_bus.publish(stranger)
        await wait_idle(service.worker_pool)
        results = [m["content"] for m in provider.router_inputs[-1] if m["role"] == "tool"]
        assert "权限不足" in results[0] and "Ticket outside this thread" in results[2]
        assert all(s in results[1] for s in (GOAL, LIMIT, "续接后的完整草稿"))
        assert reference.ticket_id != tid and store.get_ticket(reference.ticket_id).kind == TicketKind.QA
        assert LIMIT in provider.calls[-1][-1]["content"]
        assert store.find_active_subscription(stranger.thread_key) is None
        assert store.list_ticket_events(tid) == original_events
        assert (await store.list_ticket_links_async(tid))[-1]["link_mode"] == "reference_only"
        assert not store.is_thread_authorized_for_ticket(tid, stranger.channel, stranger.chat_id, stranger.thread_key)
        assert store.get_latest_artifact(tid).version == 3


async def test_simultaneous_first_mentions_serialize_before_admission(tmp_path):
    provider = RoutingScript("初稿", "包含补充信息的草稿", block_at=1)
    async with running(tmp_path, provider) as service:
        bus = service.event_bus
        first = event(1, GOAL)
        second = event(2, LIMIT)
        a, b = await asyncio.gather(bus.publish(first), bus.publish(second))
        assert a.processing_status == "routed" and b.processing_status == "bypassed"
        assert b.admission.subscribed_ticket_id == a.ticket_id == b.ticket_id
        assert service.store.find_active_subscription(first.thread_key).ticket_id == a.ticket_id
        assert len(service.store.list_tickets()) == service.router.router_llm_calls == 1
        provider.proceed.set()
        await wait_idle(service.worker_pool)
        assert [e.event_id for e in service.store.list_ticket_events(a.ticket_id)] == ["evt-1", "evt-2"]
        assert LIMIT in str(provider.calls)
        assert not bus._thread_locks


async def test_return_budget_follows_event_to_another_existing_ticket(tmp_path):
    with OrchestratorStore(tmp_path / "store.db") as store:
        first, second = [make_ticket(store, TicketKind.ISSUE_DRAFT).ticket_id for _ in range(2)]
        store.append_ticket_event(first, "evt", TicketEventRole.FOLLOWUP, QUESTION, state=TicketEventState.READ)
        store.return_followup(first, "evt", REASON)
        record = store.append_ticket_event(second, "evt", TicketEventRole.FOLLOWUP, QUESTION, state=TicketEventState.READ)
        assert record.reroute_count == 1
        with pytest.raises(ValueError, match="直接答复或说明边界"):
            store.return_followup(second, "evt", REASON)
        assert store.list_ticket_events(second) == [record]
