"""幂等接收事件，先审计决策，再执行回调。"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from loguru import logger

from keeper.security.trust import wrap_untrusted
from keeper.tracing import semconv, trace

from ..models import AdmissionResult, PolicyAction, PolicyAuditRecord, PolicyDecision, TriggerEvent
from ..store import OrchestratorStore
from .admission import EventAdmissionFilter
from .policy import OrchestratorPolicyGate

RouteCallback = Callable[[TriggerEvent, AdmissionResult, PolicyDecision], Awaitable[str | None]]
DirectWorkerCallback = Callable[[str, TriggerEvent, AdmissionResult, PolicyDecision], Awaitable[None]]
DenyReplyCallback = Callable[[TriggerEvent, str], Awaitable[None]]


@dataclass(frozen=True)
class EventDispatchOutcome:
    event_id: str
    duplicate: bool
    admission: AdmissionResult | None
    decision: PolicyDecision | None
    processing_status: str
    ticket_id: str | None = None


def format_untrusted_event_prompt(event: TriggerEvent) -> str:
    """回调构建模型输入时使用。来源标签固定，原始载荷和外部元数据不拼入提示词。"""
    return "\n".join(
        wrap_untrusted(value, source=source)
        for value, source in ((event.title, "event title"), (event.raw_text, "event body"))
        if value.strip()
    )


class EventBus:
    """回调负责快速提交任务并返回，长时间的模型调用应在下游异步执行。"""

    def __init__(
        self,
        store: OrchestratorStore,
        admission: EventAdmissionFilter,
        policy: OrchestratorPolicyGate,
        *,
        on_route: RouteCallback | None = None,
        on_direct_worker: DirectWorkerCallback | None = None,
        on_deny_reply: DenyReplyCallback | None = None,
    ) -> None:
        self.store = store
        self.admission = admission
        self.policy = policy
        self.on_route = on_route
        self.on_direct_worker = on_direct_worker
        self.on_deny_reply = on_deny_reply

    @trace.instrument("keeper.event", extract=semconv.keeper_event)
    async def publish(self, event: TriggerEvent) -> EventDispatchOutcome:
        if not await self.store.record_inbound_event_async(event):
            return EventDispatchOutcome(event.event_id, True, None, None, "duplicate")

        admission = None
        decision = None
        ticket_id = None
        try:
            # classify 可能查询 SQLite 订阅，和其他存储操作一样移出事件循环。
            admission = await asyncio.to_thread(self.admission.classify, event)
            decision = self.policy.evaluate(event, admission)
            ticket_id = decision.ticket_id
            await self.store.record_policy_audit_async(
                PolicyAuditRecord(
                    audit_id=uuid.uuid4().hex,
                    event_id=event.event_id,
                    thread_key=event.thread_key,
                    actor_id=event.actor_id,
                    actor_role=decision.actor_role,
                    admission_verdict=admission.verdict,
                    policy_mode=self.policy.config.mode,
                    policy_action=decision.action,
                    would_accept=decision.would_accept,
                    reason=decision.reason,
                    ticket_id=ticket_id,
                    created_at=time.time(),
                )
            )
            match decision.action:
                case PolicyAction.DROP:
                    status = "dropped"
                case PolicyAction.OBSERVE_LOG:
                    status = "observed"
                case PolicyAction.DENY:
                    status = "denied"
                case PolicyAction.DIRECT_TO_WORKER:
                    if not ticket_id or self.on_direct_worker is None:
                        raise RuntimeError("Direct dispatch requires a ticket_id and on_direct_worker")
                    await self.on_direct_worker(ticket_id, event, admission, decision)
                    status = "bypassed"
                case PolicyAction.ROUTE_TO_COORDINATOR:
                    if self.on_route is None:
                        raise RuntimeError("Coordinator dispatch requires on_route")
                    ticket_id = await self.on_route(event, admission, decision)
                    status = "routed"
            await self.store.update_event_status_async(
                event.event_id,
                admission_verdict=admission.verdict,
                policy_action=decision.action,
                processing_status=status,
                ticket_id=ticket_id,
            )
            if decision.action == PolicyAction.DENY and self.on_deny_reply and decision.reply_message:
                await self.on_deny_reply(event, decision.reply_message)
        except (Exception, asyncio.CancelledError) as exc:
            logger.error("Orchestrator dispatch failed for {} ({})", event.event_id, type(exc).__name__)
            await self.store.update_event_status_async(
                event.event_id,
                admission_verdict=admission.verdict if admission else None,
                policy_action=decision.action if decision else None,
                processing_status="failed",
                ticket_id=ticket_id,
                error=str(exc) or type(exc).__name__,
            )
            raise
        return EventDispatchOutcome(event.event_id, False, admission, decision, status, ticket_id)
