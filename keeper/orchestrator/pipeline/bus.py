"""幂等接收事件，先审计决策，再执行回调。"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from itertools import islice
from weakref import WeakValueDictionary

from loguru import logger

from keeper.security.trust import wrap_untrusted
from keeper.tracing import semconv, trace

from ..models import (
    AdmissionResult,
    AdmissionVerdict,
    PolicyAction,
    PolicyAuditRecord,
    PolicyDecision,
    TicketEventState,
    TriggerEvent,
)
from ..store import OrchestratorStore
from .admission import EventAdmissionFilter
from .policy import OrchestratorPolicyGate

RouteCallback = Callable[[TriggerEvent, AdmissionResult, PolicyDecision], Awaitable[str | None]]
RouteItem = tuple[TriggerEvent, AdmissionResult, PolicyDecision]
BatchRouteCallback = Callable[[list[RouteItem]], Awaitable[str | None]]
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


@dataclass
class _Pending:
    event: TriggerEvent
    outcome: EventDispatchOutcome | None = None
    error: BaseException | None = None


def can_batch(item: RouteItem) -> bool:
    event, admission, decision = item
    return (
        bool(event.thread_key)
        and decision.action == PolicyAction.ROUTE_TO_COORDINATOR
        and admission.command in (None, "/fix", "/issue")
        and admission.reason not in ("rerouted_followup", "scheduled_job")
    )


def batch_compatible(first: RouteItem, other: RouteItem) -> bool:
    event, admission, decision = first
    candidate, extra, policy = other
    return (
        can_batch(other)
        and (candidate.channel, candidate.chat_id, candidate.thread_key)
        == (event.channel, event.chat_id, event.thread_key)
        and policy.actor_role == decision.actor_role
        and extra.command in (None, admission.command)
        and (extra.command == admission.command or candidate.created_at >= event.created_at)
    )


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
        on_route_batch: BatchRouteCallback | None = None,
        router_coalesce_window_ms: int = 0,
        semantic_admission: Callable[[TriggerEvent, AdmissionResult], Awaitable[bool]] | None = None,
        on_direct_worker: DirectWorkerCallback | None = None,
        on_deny_reply: DenyReplyCallback | None = None,
    ) -> None:
        self.store = store
        self.admission = admission
        self.policy = policy
        self.on_route = on_route
        self.on_route_batch = on_route_batch
        self.router_coalesce_window_ms = router_coalesce_window_ms
        self.semantic_admission = semantic_admission
        self.on_direct_worker = on_direct_worker
        self.on_deny_reply = on_deny_reply
        self._thread_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._pending: dict[str, dict[str, _Pending]] = {}

    @trace.instrument("keeper.event", extract=semconv.keeper_event)
    async def publish(self, event: TriggerEvent) -> EventDispatchOutcome:
        if not await self.store.record_inbound_event_async(event):
            return EventDispatchOutcome(event.event_id, True, None, None, "duplicate")
        key = event.thread_key
        pending = _Pending(event)
        queue = self._pending.setdefault(key, {})
        queue[event.event_id] = pending
        try:
            async with self._thread_locks.setdefault(key, asyncio.Lock()):
                # 前一位持锁者可能已经将本事件并入批次，结果随锁一起移交。
                if pending.error is not None:
                    raise pending.error
                if pending.outcome is not None:
                    return pending.outcome
                queue.pop(event.event_id)
                return await self._dispatch(event, queue=queue)
        finally:
            queue.pop(event.event_id, None)
            if not queue and self._pending.get(key) is queue:
                del self._pending[key]

    async def republish_returned_event(
        self, event_id: str, *, from_ticket_id: str, reason: str
    ) -> EventDispatchOutcome:
        """复用原始身份和幂等键，只允许已退回的事件再次进入准入及策略流程。"""
        row = await self.store.get_event_async(event_id)
        if not row:
            raise ValueError(f"Unknown event: {event_id}")
        async with self._thread_locks.setdefault(row["thread_key"], asyncio.Lock()):
            # Worker 可能早于首次 publish 的状态落库完成，必须在持锁后重读归属。
            current = await self.store.get_event_async(event_id)
            if not current or current["ticket_id"] != from_ticket_id:
                return EventDispatchOutcome(event_id, True, None, None, "duplicate")
            returned = await self.store.list_ticket_events_async(from_ticket_id, states=[TicketEventState.RETURNED])
            if not any(e.event_id == event_id and e.reroute_count == 1 for e in returned):
                raise ValueError("Expected a returned followup from this ticket")
            current["payload"] = {**current["payload"], "from_ticket_id": from_ticket_id, "reason": reason}
            return await self._dispatch(TriggerEvent.from_dict(current), exclude_ticket_id=from_ticket_id)

    async def _admit(self, event: TriggerEvent, admission: AdmissionResult, exclude_ticket_id: str | None) -> RouteItem:
        if (
            self.semantic_admission is not None
            and admission.verdict == AdmissionVerdict.INFERRED_CANDIDATE
            and self.policy.config.mode == "auto"
            and not await self.semantic_admission(event, admission)
        ):
            admission = replace(admission, verdict=AdmissionVerdict.IGNORED, reason="semantic_rejected")
        decision = self.policy.evaluate(event, admission)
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
                ticket_id=decision.ticket_id or exclude_ticket_id,
                created_at=time.time(),
            )
        )
        return event, admission, decision

    async def _collect_batch(
        self, first: RouteItem, queue: dict[str, _Pending], backlog: int, extras: list[tuple[_Pending, RouteItem]]
    ) -> None:
        if self.router_coalesce_window_ms > 0:
            await asyncio.sleep(self.router_coalesce_window_ms / 1000)
            backlog = len(queue)
        for pending in list(islice(queue.values(), backlog)):
            event = pending.event
            admission = await asyncio.to_thread(self.admission.classify, event)
            preview = (event, admission, self.policy.evaluate(event, admission))
            # 管理、订阅、权限不同的事件是批次边界，留给各自的持锁者重新判断。
            if not batch_compatible(first, preview):
                break
            if queue.pop(event.event_id, None) is None:
                continue
            try:
                item = await self._admit(event, admission, None)
                if item[2].action == PolicyAction.DROP:
                    pending.outcome = await self._finish(item, "dropped", None)
                else:
                    extras.append((pending, item))
            except (Exception, asyncio.CancelledError) as exc:
                pending.error = exc
                await self._finish(preview, "failed", None, error=str(exc) or type(exc).__name__)
                if isinstance(exc, asyncio.CancelledError):
                    raise

    async def _dispatch(
        self, event: TriggerEvent, *, exclude_ticket_id: str | None = None, queue: dict[str, _Pending] | None = None
    ) -> EventDispatchOutcome:
        admission = None
        decision = None
        ticket_id = None
        extras: list[tuple[_Pending, RouteItem]] = []
        # 零窗口只取拿锁时的积压，保留单条后续消息在新订阅上直达 Worker 的语义。
        backlog = len(queue) if queue else 0
        try:
            # classify 可能查询 SQLite 订阅，和其他存储操作一样移出事件循环。
            admission = await asyncio.to_thread(self.admission.classify, event, exclude_ticket_id=exclude_ticket_id)
            item = await self._admit(event, admission, exclude_ticket_id)
            _, admission, decision = item
            ticket_id = decision.ticket_id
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
                    if self.on_route_batch and queue is not None and can_batch(item):
                        await self._collect_batch(item, queue, backlog, extras)
                    if self.on_route_batch and (extras or self.on_route is None):
                        batch = [item, *(extra for _, extra in extras)]
                        ticket_id = await self.on_route_batch(sorted(batch, key=lambda it: it[0].created_at))
                        for pending, extra in extras:
                            pending.outcome = await self._finish(extra, "routed", ticket_id)
                    elif self.on_route is not None:
                        ticket_id = await self.on_route(*item)
                    else:
                        raise RuntimeError("Coordinator dispatch requires on_route")
                    status = "routed"
            outcome = await self._finish(item, status, ticket_id, clear_ticket_id=bool(exclude_ticket_id and not ticket_id))
            if decision.action == PolicyAction.DENY and self.on_deny_reply and decision.reply_message:
                await self.on_deny_reply(event, decision.reply_message)
            return outcome
        except (Exception, asyncio.CancelledError) as exc:
            logger.error("Orchestrator dispatch failed for {} ({})", event.event_id, type(exc).__name__)
            for pending, extra in extras:
                if pending.outcome is None:
                    pending.error = exc
            for pending, extra in extras:
                if pending.error is not None:
                    await self._finish(extra, "failed", ticket_id, error=str(exc) or type(exc).__name__)
            await self.store.update_event_status_async(
                event.event_id,
                admission_verdict=admission.verdict if admission else None,
                policy_action=decision.action if decision else None,
                processing_status="failed",
                ticket_id=ticket_id,
                clear_ticket_id=bool(exclude_ticket_id and not ticket_id),
                error=str(exc) or type(exc).__name__,
            )
            raise

    async def _finish(
        self, item: RouteItem, status: str, ticket_id: str | None, *, clear_ticket_id: bool = False, error: str | None = None
    ) -> EventDispatchOutcome:
        event, admission, decision = item
        await self.store.update_event_status_async(
            event.event_id,
            admission_verdict=admission.verdict,
            policy_action=decision.action,
            processing_status=status,
            ticket_id=ticket_id,
            clear_ticket_id=clear_ticket_id,
            error=error,
        )
        return EventDispatchOutcome(event.event_id, False, admission, decision, status, ticket_id)
