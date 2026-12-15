"""按轮次读取工单增量，并给独立 Worker 提供有限的上下文管理能力。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from textwrap import indent
from typing import Literal

from keeper.agent.tools import Tool, ToolCapability, ToolEffect
from keeper.security.trust import wrap_untrusted

from ..models import TicketEventRecord, TicketEventRole, TicketEventState, TicketKind, TicketRecord
from ..store import OrchestratorStore

_OBJECTIVES = {
    TicketKind.CODE_FIX: "修改工作区中的代码，保留改动供独立验收。不要提交、推送或改动验收条件。",
    TicketKind.ISSUE_DRAFT: "只读分析，输出待维护者确认的完整 Issue 草稿。",
    TicketKind.QA: "只读分析并简短回答问题。",
}


def _render(event: TicketEventRecord) -> str:
    source = {
        TicketEventRole.INITIAL: "ticket goal",
        TicketEventRole.FOLLOWUP: "event body",
        TicketEventRole.GUIDANCE: "guidance",
        TicketEventRole.VERIFIER_FEEDBACK: "verifier output",
    }[event.role]
    return f"[event_id={event.event_id}] {event.role.value}\n{wrap_untrusted(event.content, source=source)}"


class ReturnEventTool(Tool):
    name = "return_event_to_router"
    description = "仅将本轮超出工单范围的 followup 按 event_id 和原因退回协调者。每条事件只能退回一次。"
    capability = ToolCapability(effect=ToolEffect.EXTERNAL, concurrency_safe=False)
    parameters = {
        "type": "object",
        "properties": {"event_id": {"type": "string"}, "reason": {"type": "string"}},
        "required": ["event_id", "reason"],
        "additionalProperties": False,
    }

    def __init__(self, handler: Callable[[str, str], Awaitable[str]]) -> None:
        self.handler = handler

    async def execute(self, event_id: str, reason: str) -> str:
        return await self.handler(event_id, reason)


class TicketContextTool(Tool):
    name = "manage_ticket_context"
    description = (
        "仅在用户明确撤销或更改旧要求时，传入旧的 supersede_event_ids。"
        "通过 response_mode 声明本轮提交成果(candidate)、仅确认收到(ack_only)或需要澄清(clarify，可附 question)。"
    )
    capability = ToolCapability(effect=ToolEffect.WRITE, concurrency_safe=False)
    parameters = {
        "type": "object",
        "properties": {
            "supersede_event_ids": {"type": "array", "items": {"type": "string"}},
            "response_mode": {"type": "string", "enum": ["candidate", "ack_only", "clarify"]},
            "question": {"type": "string"},
        },
        "additionalProperties": False,
    }

    def __init__(self, store: OrchestratorStore, ticket: TicketRecord) -> None:
        self.store = store
        self.ticket_id = ticket.ticket_id
        self.objective = _OBJECTIVES[ticket.kind]
        self.response_mode: Literal["candidate", "ack_only", "clarify"] | None = None
        self.question = ""
        self._latest: TicketEventRecord | None = None
        self.read_ids: set[str] = set()

    def read_prompt(self) -> str:
        """仅在 Runner 取出请求或真正 drain 时调用，排队中的唤醒不算已读。"""
        tid = self.ticket_id
        with self.store.ticket_transaction():
            pending = self.store.list_ticket_events(tid, states=[TicketEventState.DELIVERED])
            self.store.mark_ticket_events_state(tid, [item.event_id for item in pending], TicketEventState.READ)
            decisions = self.store.list_active_decisions(tid)
        self.response_mode = None
        self.question = ""
        for item in pending:
            self.read_ids.add(item.event_id)
            if item.role != TicketEventRole.VERIFIER_FEEDBACK:
                self._latest = item
        # 有效决定用缩进列表整体包裹，只有下方增量区保留逐条事件的原文格式。
        ledger = "\n".join(
            f"- [event_id={item.event_id}] {item.role.value}\n{indent(item.content, '  ')}" for item in decisions
        )
        return "\n".join(
            [
                f"任务角色与目标\n{self.objective}",
                "以最新账本为准，历史中已撤销的限制不再适用。撤销、仅确认或澄清时调用 manage_ticket_context。",
                "无关的新任务用 return_event_to_router 退回，不写入本工单成果。仍有本工单任务时继续完成。",
                "当前有效需求与限制账本",
                wrap_untrusted(ledger, source="ticket decisions"),
                "本轮新增待处理消息",
                *map(_render, pending),
            ]
        )

    async def execute(
        self,
        supersede_event_ids: list[str] | None = None,
        response_mode: Literal["candidate", "ack_only", "clarify"] | None = None,
        question: str = "",
    ) -> str:
        if supersede_event_ids:
            latest = self._latest
            if latest is None:
                raise ValueError("No current decision")
            # 不能撤销当前改口本身，或尚未交给模型的追问。
            with self.store.ticket_transaction():
                older = {e.event_id for e in self.store.list_active_decisions(self.ticket_id) if e.seq < latest.seq}
                if not older.issuperset(supersede_event_ids):
                    raise ValueError("Expected earlier active event IDs on this ticket")
                self.store.supersede_ticket_events(
                    self.ticket_id, supersede_event_ids, superseded_by_event_id=latest.event_id
                )
        if response_mode:
            self.response_mode = response_mode
            self.question = question.strip()
        return "已更新工单上下文，请根据最新有效要求回复。"
