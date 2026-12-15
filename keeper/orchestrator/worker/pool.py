"""按工单持有 AgentLoop，Spine Lane 独占一次修复、验收与重试的顺序。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import posixpath
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Protocol
from weakref import WeakValueDictionary

from loguru import logger

from keeper.call_efficiency import CallEfficiency, CallEfficiencyProvider, CallRecord
from keeper.call_efficiency.pricing import estimate_cost_usd
from keeper.config.keeper import OrchestratorConfig
from keeper.providers.base import LLMProvider
from keeper.session.manager import SessionManager
from keeper.spine import (
    BusyPolicy,
    ChatType,
    Emit,
    Origin,
    OriginPools,
    Scheduler,
    Source,
    Text,
    ToolEvent,
    ToolPhase,
    TurnEnded,
    TurnEvent,
    TurnFailed,
    TurnHandle,
    TurnOutcome,
    TurnRequest,
    TurnStarted,
    Usage,
)
from keeper.spine.runner import Drain
from keeper.tracing import context as trace_context
from keeper.tracing import semconv, trace

from ..models import (
    TERMINAL_TICKET_STATUSES,
    CandidateEvidence,
    ReceiptKind,
    TicketArtifact,
    TicketEventRole,
    TicketKind,
    TicketRecord,
    TicketStatus,
    TriggerEvent,
    WorkerCompletionReceipt,
    WorkerHeartbeat,
)
from ..store import OrchestratorStore
from .context import ReturnEventTool, TicketContextTool
from .worktree_isolation import CommandRunner, TicketWorktreeManager, run_git_operation

if TYPE_CHECKING:
    from keeper.agent.loop import AgentLoop

WorkerExecutor = Callable[[TicketRecord, TurnRequest, Emit, Drain], Awaitable[TurnOutcome | str]]
ReceiptCallback = Callable[[WorkerCompletionReceipt], Awaitable[None]]


class EventReturnCallback(Protocol):
    async def __call__(self, event_id: str, *, from_ticket_id: str, reason: str) -> object: ...


_ACK_ONLY = re.compile(
    r"(?:好的?[，,\s]*)?(?:已?收到|已?知悉|明白了?|了解了?|已记下|已记录|确认收到)"
    r"了?(?:这条|你的|您的)?(?:补充信息|补充|要求|信息|限制)?(?:[，, ]+已(?:记录|记下|收到)了?)?[。！!~.]*"
    r"|(?:好的?|ok(?:ay)?|got it|noted|acknowledged|received|understood)[。！!~.]*",
    re.IGNORECASE,
)


class _WorkerScheduler(Scheduler):
    def _effective_busy(self, req: TurnRequest) -> BusyPolicy:
        # 默认 Scheduler 防止系统来源打断用户。这台调度器只托管后台工单，没有用户 Lane。
        if req.origin is Origin.SUBAGENT and req.busy is BusyPolicy.INJECT:
            return BusyPolicy.INJECT
        return super()._effective_busy(req)


class TicketWorkerRunner:
    """可注入只需返回文本的执行器，或使用完整的 run_turn 事件和 drain 协议。"""

    def __init__(self, pool: WorkerPool, executor: WorkerExecutor | None) -> None:
        self.pool = pool
        self.executor = executor
        self._loops: dict[str, AgentLoop] = {}
        self._closing: set[asyncio.Task[None]] = set()

    def _agent(self, ticket: TicketRecord) -> AgentLoop:
        from keeper.agent.loop import AgentLoop

        pool = self.pool
        if not pool.provider:
            raise ValueError("Worker requires provider or worker_executor")
        if ticket.ticket_id not in self._loops:
            disabled = ["message", "ask_user", "spawn", "web_fetch", "web_search"]
            workspace = pool.repo_root
            if ticket.kind == TicketKind.CODE_FIX:
                if pool.config.worker.use_worktree_isolation:
                    workspace = Path(ticket.repair_worktree)
            else:
                disabled.extend(["exec", "write_file", "edit_file"])
            self._loops[ticket.ticket_id] = AgentLoop(
                provider=pool.provider,
                model=pool.model,
                max_iterations=pool.config.worker.max_iterations,
                workspace=workspace,
                state=pool.state_dir / "orchestrator" / "runtime" / ticket.ticket_id,
                restrict_to_workspace=True,
                interactive=False,
                session_manager=pool.session_manager,
                call_efficiency=pool.call_efficiency,
                disabled_tools=disabled,
            )
        return self._loops[ticket.ticket_id]

    async def run(self, req: TurnRequest, emit: Emit, drain: Drain) -> TurnOutcome:
        ticket = await self.pool.ticket_for_lane(req.conversation)
        key = ticket.worker_session_key
        context = self.pool._turns[key].context

        def consume(wakeup: TurnRequest, busy: BusyPolicy) -> TurnRequest:
            self.pool._wakeups.pop(key, None)
            return replace(wakeup, text=context.read_prompt(), busy=busy)

        def read_injected() -> list[TurnRequest]:
            injected = drain()
            return [consume(injected[-1], BusyPolicy.INJECT)] if injected else []

        req = consume(req, BusyPolicy.APPEND)
        # 关闭 tracing 时 Scheduler 不建 span，仍须给 CallEfficiencyProvider 绑定工单会话。
        ctx = trace_context.current()
        scope = (
            nullcontext()
            if ctx and ctx.session_key == ticket.worker_session_key
            else trace_context.turn_scope(
                session_key=ticket.worker_session_key,
                channel=req.source.channel,
                chat_id=req.source.chat_id,
                root_span_id=trace_context.new_span_id(),
            )
        )
        with scope:
            token = self.pool._current_turn.set(self.pool._turns[key])
            try:
                if self.executor:
                    result = await self.executor(ticket, req, emit, read_injected)
                    if isinstance(result, str):
                        await emit(Text(result))
                        return TurnOutcome(Usage(0, 0, 0), explicit_reply=True)
                    if not isinstance(result, TurnOutcome):
                        raise TypeError("worker_executor must return text or TurnOutcome")
                    return result
                agent = self._agent(ticket)
                agent.tools.register(context, replace=True)
                agent.tools.register(ReturnEventTool(self.pool.return_event_to_router), replace=True)
                return await agent.run_turn(req, emit, read_injected, stream=False)
            finally:
                self.pool._current_turn.reset(token)

    def release(self, ticket_id: str) -> None:
        if agent := self._loops.pop(ticket_id, None):
            agent.begin_close()
            task = asyncio.create_task(agent.close())
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)

    async def aclose(self) -> None:
        await asyncio.gather(*(agent.close() for agent in self._loops.values()), *self._closing)
        self._loops.clear()


@dataclass
class _Turn:
    heartbeat: WorkerHeartbeat
    previous_call: CallRecord | None
    context: TicketContextTool
    previous_status: TicketStatus
    pending_actions: dict[str, tuple[str, str]] = field(default_factory=dict)
    returned: dict[str, str] = field(default_factory=dict)
    full_text: str = ""
    summary: str = ""
    artifact: TicketArtifact | None = None
    receipt_kind: ReceiptKind = ReceiptKind.CANDIDATE_PRODUCED

    @property
    def returned_only(self) -> bool:
        return bool(self.returned) and self.context.read_ids == self.returned.keys()


class WorkerPool:
    def __init__(
        self,
        config: OrchestratorConfig,
        store: OrchestratorStore,
        repo_root: Path,
        state_dir: Path,
        *,
        provider: LLMProvider | None = None,
        default_model: str | None = None,
        session_manager: SessionManager | None = None,
        call_efficiency: CallEfficiency | None = None,
        worktree_manager: TicketWorktreeManager | None = None,
        worker_executor: WorkerExecutor | None = None,
        command_runner: CommandRunner | None = None,
        on_receipt: ReceiptCallback | None = None,
        on_event_returned: EventReturnCallback | None = None,
    ) -> None:
        if config.worker.max_concurrent < 1:
            raise ValueError("worker.max_concurrent must be positive")
        self.config = config
        self.store = store
        self.repo_root = repo_root.resolve()
        self.state_dir = state_dir.resolve()
        self.provider = provider
        self.model = config.worker.model or default_model or (provider.get_default_model() if provider else "")
        self.session_manager = session_manager or SessionManager(self.state_dir / "orchestrator")
        if call_efficiency is None and isinstance(provider, CallEfficiencyProvider):
            call_efficiency = provider.controller
        self._owns_efficiency = call_efficiency is None
        self.call_efficiency = call_efficiency or CallEfficiency(persist=False, telemetry_dir=self.state_dir)
        self.worktree_manager = worktree_manager or TicketWorktreeManager(self.repo_root, self.state_dir)
        self.command_runner = command_runner
        self.on_receipt = on_receipt
        self.on_event_returned = on_event_returned
        self.on_progress: Callable[[TicketRecord, WorkerHeartbeat], None] | None = None
        self._lanes: dict[str, str] = {}
        self._turns: dict[str, _Turn] = {}
        self._current_turn: ContextVar[_Turn] = ContextVar("worker_turn")
        self._previous_status: dict[str, TicketStatus] = {}
        # 同一批未读事件共用一次唤醒。只有 Runner 真正取出这批输入时才释放句柄。
        self._wakeups: dict[str, TurnHandle] = {}
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._closed = False
        self._runner = TicketWorkerRunner(self, worker_executor)
        self._pools = OriginPools(user=1, system=config.worker.max_concurrent)
        self._scheduler = _WorkerScheduler(self._runner, self._pools, self._on_event)

    def ticket_lock(self, ticket_id: str) -> asyncio.Lock:
        """同一工单的首次建树与候选交付互斥，不占用其他工单的 Lane。"""
        return self._locks.setdefault(ticket_id, asyncio.Lock())

    def _ticket(self, ticket_id: str) -> TicketRecord:
        ticket = self.store.get_ticket(ticket_id)
        if ticket is None:
            raise ValueError(f"Unknown ticket: {ticket_id}")
        return ticket

    async def return_event_to_router(self, event_id: str, reason: str) -> str:
        """真实工具和脚本执行器共用轮次身份，模型不能指定来源工单。"""
        turn = self._current_turn.get(None)
        if not turn or self._turns.get(turn.heartbeat.worker_session_key) is not turn:
            raise ValueError("没有正在执行的工单轮次")
        if self.on_event_returned is None:
            raise ValueError("未配置退回路径，请在当前上下文内直接答复或说明边界")
        self.store.return_followup(turn.heartbeat.ticket_id, event_id, reason)
        turn.returned[event_id] = reason
        return "已退回该追问。请继续本工单的其他工作，若无其他工作则结束本轮。"

    async def ticket_for_lane(self, key: str | None) -> TicketRecord:
        ticket = self._workable(self._lanes[key or ""])
        # 同步 resume 也能恢复首次派发前中断、或修复目录已丢失的工单。
        if ticket.kind == TicketKind.CODE_FIX:
            expected = self.repo_root
            if self.config.worker.use_worktree_isolation:
                expected = self.worktree_manager.worktrees / ticket.ticket_id / "repair"
            if not ticket.base_sha or ticket.repair_worktree != str(expected) or not expected.is_dir():
                return await self._prepare(ticket)
        return ticket

    def _workable(self, ticket_id: str) -> TicketRecord:
        ticket = self._ticket(ticket_id)
        if self._closed or ticket.status in TERMINAL_TICKET_STATUSES:
            raise ValueError(f"Ticket cannot be dispatched: {ticket_id}")
        return ticket

    async def _prepare(self, ticket: TicketRecord) -> TicketRecord:
        if ticket.kind != TicketKind.CODE_FIX:
            return ticket
        manager = self.worktree_manager
        if self.config.worker.use_worktree_isolation:
            path, sha = await run_git_operation(manager.prepare_repair_worktree, ticket.ticket_id, ticket.base_sha)
        else:
            path = self.repo_root
            sha = await run_git_operation(manager.resolve_base_sha, ticket.base_sha)
        self._workable(ticket.ticket_id)
        return self.store.update_ticket(ticket.ticket_id, base_sha=sha, repair_worktree=str(path))

    async def dispatch_ticket(
        self,
        ticket_id: str,
        prompt: str | None = None,
        *,
        source: Source | None = None,
    ) -> TurnHandle:
        return await self._enqueue(ticket_id, prompt, source=source, inject=False)

    async def _enqueue(
        self,
        ticket_id: str,
        prompt: str | None,
        *,
        source: Source | None = None,
        inject: bool,
        event: TriggerEvent | None = None,
    ) -> TurnHandle:
        async with self.ticket_lock(ticket_id):
            ticket = self._workable(ticket_id)
            key = ticket.worker_session_key
            self._ensure_initial(ticket)
            if event:
                self.store.append_ticket_event(
                    ticket_id,
                    event.event_id,
                    TicketEventRole.FOLLOWUP,
                    "\n".join(filter(None, (event.title, event.raw_text))),
                    actor_id=event.actor_id,
                    thread_key=event.thread_key,
                )
            if prompt:
                self._add_guidance(ticket, prompt)
            if not self._scheduler.has_pending_or_running(key):
                ticket = await self._prepare(ticket)
            busy = BusyPolicy.INJECT if inject and self._scheduler.has_inflight(key) else BusyPolicy.APPEND
            return self._submit(ticket, source=source, busy=busy)

    def _ensure_initial(self, ticket: TicketRecord) -> None:
        # 兼容升级前或本地 CLI 创建、尚未登记初始事件的工单。
        event_id = ticket.metadata.get("event_id")
        if not event_id and any(
            e.role == TicketEventRole.INITIAL for e in self.store.list_ticket_events(ticket.ticket_id)
        ):
            return
        self.store.append_ticket_event(
            ticket.ticket_id,
            event_id or f"initial:{ticket.ticket_id}",
            TicketEventRole.INITIAL,
            ticket.goal,
            actor_id=ticket.requester_id,
            thread_key=ticket.source_thread_key,
        )

    def _add_guidance(self, ticket: TicketRecord, guidance: str, event: TriggerEvent | None = None) -> None:
        self.store.append_ticket_event(
            ticket.ticket_id,
            event.event_id if event else uuid.uuid4().hex,
            TicketEventRole.GUIDANCE,
            guidance,
            actor_id=event.actor_id if event else "",
            thread_key=event.thread_key if event else ticket.source_thread_key,
        )

    def _submit(
        self,
        ticket: TicketRecord,
        *,
        source: Source | None = None,
        busy: BusyPolicy = BusyPolicy.APPEND,
    ) -> TurnHandle:
        key = ticket.worker_session_key
        if self._lanes.setdefault(key, ticket.ticket_id) != ticket.ticket_id:
            raise ValueError("Worker session already belongs to another ticket")
        if (queued := self._wakeups.get(key)) and not queued.done():
            return queued
        if ticket.status not in (TicketStatus.DISPATCHED, TicketStatus.RUNNING, TicketStatus.VERIFYING):
            self._previous_status[key] = ticket.status
        if not self._scheduler.has_pending_or_running(key) or ticket.status not in (
            TicketStatus.RUNNING,
            TicketStatus.VERIFYING,
        ):
            with self.store.ticket_transaction():
                self.store.finish_read_events(ticket.ticket_id, replay=True)
                # CLI 续跑指令只消费一次，澄清时回到 OPEN 不应重复执行旧指令。
                metadata = self._ticket(ticket.ticket_id).metadata
                metadata.pop("resume_guidance", None)
                self.store.update_ticket(
                    ticket.ticket_id, status=TicketStatus.DISPATCHED, blocked_reason="", metadata=metadata
                )
        source = source or Source(
            ticket.source_channel,
            ticket.source_chat_id,
            ticket.requester_id,
            ChatType.GROUP,
            extras={"thread_key": ticket.source_thread_key},
        )
        handle = self._scheduler.submit(
            TurnRequest(origin=Origin.SUBAGENT, source=source, text="", conversation=key, busy=busy)
        )
        self._wakeups[key] = handle
        return handle

    async def submit_subscribed_event(self, ticket_id: str, event: TriggerEvent) -> TurnHandle:
        return await self._enqueue(ticket_id, None, inject=True, event=event)

    def resume_ticket(self, ticket_id: str, guidance: str = "", *, event: TriggerEvent | None = None) -> TurnHandle:
        ticket = self._workable(ticket_id)
        if self.ticket_lock(ticket_id).locked():
            raise ValueError("Ticket is being prepared or delivered")
        self._ensure_initial(ticket)
        if guidance.strip():
            self._add_guidance(ticket, guidance, event)
        busy = BusyPolicy.INJECT if self.has_inflight(ticket_id) else BusyPolicy.APPEND
        return self._submit(ticket, busy=busy)

    def release_ticket(self, ticket: TicketRecord) -> None:
        """结束工单后释放会话资源。已持久化的历史、补丁和修复树仍可查阅。"""
        if ticket.status in TERMINAL_TICKET_STATUSES and ticket.worker_session_key not in self._turns:
            self._runner.release(ticket.ticket_id)
            if not self._scheduler.has_pending_or_running(ticket.worker_session_key):
                self._lanes.pop(ticket.worker_session_key, None)

    def cancel_ticket(self, ticket_id: str, *, reason: str = "") -> int:
        ticket = self._ticket(ticket_id)
        # CLI 可通过另一个 SQLite 连接先完成状态变更，宿主仍需中断本地 Lane。
        if ticket.status not in TERMINAL_TICKET_STATUSES:
            ticket = self.store.update_ticket(ticket_id, status=TicketStatus.CANCELLED, blocked_reason=reason)
        elif ticket.status != TicketStatus.CANCELLED:
            return 0
        stopped = self._scheduler.cancel_conversation(ticket.worker_session_key)
        self._wakeups.pop(ticket.worker_session_key, None)
        self._previous_status.pop(ticket.worker_session_key, None)
        self.store.finish_read_events(ticket_id, replay=True)
        self.release_ticket(ticket)
        if hb := self.store.get_heartbeat(ticket_id):
            self.store.upsert_heartbeat(replace(hb, phase="cancelled", last_heartbeat_at=time.time()))
        return stopped

    def has_inflight(self, ticket_id: str) -> bool:
        ticket = self.store.get_ticket(ticket_id)
        return bool(ticket and self._scheduler.has_inflight(ticket.worker_session_key))

    def active_ticket_ids(self) -> list[str]:
        self._lanes = {key: tid for key, tid in self._lanes.items() if self._scheduler.has_pending_or_running(key)}
        return list(self._lanes.values())

    def _heartbeat(self, turn: _Turn, **fields) -> None:
        turn.heartbeat = replace(turn.heartbeat, last_heartbeat_at=time.time(), **fields)
        self.store.upsert_heartbeat(turn.heartbeat)

    def _action(self, ticket: TicketRecord, event: ToolEvent) -> tuple[str, str]:
        """只保存动作签名和写入目标。命令、查询和正文等参数不进入心跳。"""
        name = (event.target_name or event.name).strip().casefold()
        args = event.target_arguments or event.arguments or {}
        path = args.get("path") or args.get("file_path")
        if isinstance(path, str) and path:
            path = posixpath.normpath(path.replace("\\", "/"))
            root = Path(ticket.repair_worktree or self.repo_root)
            if Path(path).is_relative_to(root):
                path = Path(path).relative_to(root).as_posix()
            return f"{name}:{path}", path if name in ("write_file", "edit_file") else ""
        if args:
            data = json.dumps(args, sort_keys=True, default=str).encode()
            name += ":" + hashlib.sha256(data).hexdigest()[:16]
        return name, ""

    def _tool_event(self, turn: _Turn, event: ToolEvent) -> None:
        hb = turn.heartbeat
        ticket = self._ticket(hb.ticket_id)
        if ticket.status != TicketStatus.RUNNING:
            return
        actions, touched = hb.recent_actions, hb.touched_files
        call_id = event.target_call_id or event.tool_call_id
        signature, count = hb.last_error_signature, hb.consecutive_tool_errors
        if event.phase == ToolPhase.START:
            # COMPLETE 通常不带参数，按调用 ID 配对，允许并行工具乱序完成。
            turn.pending_actions[call_id] = self._action(ticket, event)
        elif event.phase == ToolPhase.COMPLETE:
            action, target = turn.pending_actions.pop(call_id, None) or self._action(ticket, event)
            if event.failed:
                current = f"{event.name}:{event.result_preview[:80]}"
                count = count + 1 if current == signature else 1
                signature = current
                actions = ()
            else:
                signature, count = "", 0
                actions = (*actions[-11:], action)
                if target and target not in touched:
                    touched = (*touched, target)
        # 验收前的巡检也需要看到本轮模型用量。快照不入账，终态仍只累加一次。
        cost, tokens = self._turn_usage(turn)
        self._heartbeat(
            turn,
            cost_usd=ticket.cost_usd + cost,
            total_tokens=ticket.total_tokens + tokens,
            last_tool_name=event.name,
            last_error_signature=signature,
            consecutive_tool_errors=count,
            iteration=hb.iteration + int(event.phase == ToolPhase.START),
            recent_actions=actions,
            touched_files=touched,
        )
        if self.on_progress and event.phase == ToolPhase.COMPLETE:
            self.on_progress(ticket, turn.heartbeat)

    def _turn_usage(self, turn: _Turn) -> tuple[float, int]:
        # AgentLoop 的 Usage 只描述最后一次调用。按会话过滤共享环形账本中的本轮新增记录。
        hb = turn.heartbeat
        tokens, cost = 0, 0.0
        for call in reversed(self.call_efficiency.records):
            if call is turn.previous_call:
                break
            if call.session_key == hb.worker_session_key:
                tokens += call.usage.total_tokens or (call.usage.input_tokens + call.usage.output_tokens)
                cost += call.estimated_cost_usd or 0.0
        return cost, tokens

    def _account(self, turn: _Turn, usage: Usage) -> TicketRecord:
        cost, tokens = self._turn_usage(turn)
        if not tokens:
            tokens = usage.total_tokens or usage.prompt_tokens + usage.completion_tokens
            if tokens and self.model:
                cost = (
                    estimate_cost_usd(
                        self.model,
                        usage.prompt_tokens,
                        usage.completion_tokens,
                        allow_network=False,
                        allow_litellm_import=False,
                    )
                    or 0.0
                )
        return self.store.add_ticket_usage(turn.heartbeat.ticket_id, cost, tokens)

    async def _on_event(self, event: TurnEvent) -> None:
        if not isinstance(event, (TurnStarted, ToolEvent, Text, TurnEnded, TurnFailed)):
            return
        key = event.conversation_id or ""
        tid = self._lanes[key]
        if isinstance(event, TurnStarted):
            ticket = self._workable(tid)
            self.store.update_ticket(tid, status=TicketStatus.RUNNING, blocked_reason="")
            previous = self.store.get_heartbeat(tid)
            continuing = previous and previous.phase in ("running", "verifying")
            hb = WorkerHeartbeat(
                tid, key, "running", time.time(), cost_usd=ticket.cost_usd, total_tokens=ticket.total_tokens,
                recent_actions=previous.recent_actions if continuing else (),
                touched_files=previous.touched_files if previous else (),
                stagnant_verifications=previous.stagnant_verifications if continuing else 0,
            )
            calls = self.call_efficiency.records
            self._turns[key] = _Turn(
                hb, calls[-1] if calls else None, TicketContextTool(self.store, ticket),
                self._previous_status.pop(key, TicketStatus.OPEN),
            )
            self.store.upsert_heartbeat(hb)
        elif isinstance(event, ToolEvent):
            self._tool_event(self._turns[key], event)
        elif isinstance(event, Text):
            turn = self._turns[key]
            turn.full_text = event.content.strip()
            turn.summary = turn.full_text[:560]
        else:
            turn = self._turns.pop(key)
            try:
                await self._complete_turn(tid, turn, event)
            finally:
                # 回调可能再次派发 Worker。原工单已结算，且不再占用并发槽、工单锁或事务。
                if self.on_event_returned:
                    for event_id, reason in turn.returned.items():
                        try:
                            await self.on_event_returned(event_id, from_ticket_id=tid, reason=reason)
                        except Exception:
                            logger.exception("Failed to reroute {} from {}", event_id, tid)

    async def _complete_turn(self, tid: str, turn: _Turn, event: TurnEnded | TurnFailed) -> None:
        failed = isinstance(event, TurnFailed)
        ticket = self._account(turn, Usage(0, 0, 0) if failed else event.usage)
        if failed or ticket.status != TicketStatus.RUNNING:
            self.store.finish_read_events(tid, replay=True)
        # 取消后的 TurnFailed 晚于 Watchdog 写入，不能覆盖熔断状态和原因。
        if ticket.status != TicketStatus.RUNNING:
            self.release_ticket(ticket)
            return
        if failed and event.cancelled and not turn.returned_only:
            self.store.update_ticket(tid, status=TicketStatus.INTERRUPTED_RECOVERABLE, blocked_reason="interrupted")
            return
        try:
            if turn.returned_only:
                ticket = self._finish(tid, turn, None)
                if ticket is None:
                    return
            elif failed:
                turn.receipt_kind = ReceiptKind.FAILED
                ticket = self.store.update_ticket(
                    tid,
                    status=TicketStatus.BLOCKED,
                    blocked_reason="worker_error",
                    result_summary="Worker 运行失败",
                )
            else:
                evidence = None
                if (
                    ticket.kind == TicketKind.CODE_FIX
                    and turn.context.response_mode not in ("ack_only", "clarify")
                    and not self.store.has_unprocessed_events(tid)
                ):
                    # 验收也受后台并发上限约束，期间仍可能有追问或取消。
                    async with self._pools.for_origin(Origin.SUBAGENT):
                        evidence = await self._verify(ticket, turn)
                ticket = self._finish(tid, turn, evidence)
                if ticket is None:
                    return
        except asyncio.CancelledError:
            self.store.finish_read_events(tid, replay=True)
            if self._ticket(tid).status in (TicketStatus.RUNNING, TicketStatus.VERIFYING):
                self.store.update_ticket(
                    tid, status=TicketStatus.INTERRUPTED_RECOVERABLE, blocked_reason="interrupted"
                )
            raise
        except Exception:
            logger.exception("Orchestrator completion failed for {}", tid)
            self.store.finish_read_events(tid, replay=True)
            if self._ticket(tid).status not in (TicketStatus.RUNNING, TicketStatus.VERIFYING):
                return
            turn.receipt_kind = ReceiptKind.FAILED
            verification = ticket.kind == TicketKind.CODE_FIX
            ticket = self.store.update_ticket(
                tid,
                status=TicketStatus.BLOCKED,
                blocked_reason="verifier_error" if verification else "artifact_error",
                result_summary="验收环境异常" if verification else "保存成果失败",
            )
        self._heartbeat(turn, phase=ticket.status.value, cost_usd=ticket.cost_usd, total_tokens=ticket.total_tokens)
        self.release_ticket(ticket)
        await self._notify(ticket, turn, 0.0 if failed else event.latency_ms)

    def _finish(self, tid: str, turn: _Turn, evidence: CandidateEvidence | None) -> TicketRecord | None:
        # 同一写事务覆盖最后一次未读检查、成果版本、READ 结算和订阅解绑。
        with self.store.ticket_transaction():
            ticket = self._ticket(tid)
            if ticket.status not in (TicketStatus.RUNNING, TicketStatus.VERIFYING) or self._closed:
                self.store.finish_read_events(tid, replay=True)
                return None
            self.store.finish_read_events(tid)
            if self.store.has_unprocessed_events(tid):
                # Lane 会将未 drain 的 INJECT 自动转为 APPEND；无对应唤醒时补交一次。
                self._previous_status[ticket.worker_session_key] = turn.previous_status
                self._submit(ticket, busy=BusyPolicy.APPEND)
                return None
            if turn.returned_only:
                turn.receipt_kind = ReceiptKind.EVENT_RETURNED
                return self.store.update_ticket(tid, status=turn.previous_status)
            mode = turn.context.response_mode
            if mode == "clarify":
                turn.receipt_kind = ReceiptKind.CLARIFICATION_NEEDED
                return self.store.update_ticket(tid, status=TicketStatus.OPEN)
            if mode == "ack_only" or (
                mode is None
                and ticket.kind == TicketKind.ISSUE_DRAFT
                and _ACK_ONLY.fullmatch(turn.full_text)
                and self.store.get_latest_artifact(tid)
            ):
                turn.artifact = self.store.get_latest_artifact(tid)
                turn.receipt_kind = ReceiptKind.ACKNOWLEDGED
                ready = (ticket.kind == TicketKind.ISSUE_DRAFT and turn.artifact is not None) or (
                    ticket.evidence is not None and ticket.evidence.exit_code == 0
                )
                return self.store.update_ticket(
                    tid, status=TicketStatus.CANDIDATE_READY if ready else TicketStatus.OPEN
                )
            if ticket.kind == TicketKind.CODE_FIX:
                return self._finish_verification(ticket, turn, evidence)
            turn.artifact = self._save_artifact(ticket, turn)
            if not turn.artifact.is_new_version:
                turn.receipt_kind = ReceiptKind.ACKNOWLEDGED
            elif ticket.kind == TicketKind.QA:
                turn.receipt_kind = ReceiptKind.ANSWER_READY
            status = TicketStatus.COMPLETED if ticket.kind == TicketKind.QA else TicketStatus.CANDIDATE_READY
            return self.store.update_ticket(tid, status=status, result_summary=turn.summary)

    def _save_artifact(self, ticket: TicketRecord, turn: _Turn) -> TicketArtifact:
        return self.store.save_ticket_artifact(
            ticket.ticket_id,
            ticket.kind.value,
            turn.full_text,
            content_path=self.state_dir / "orchestrator" / "artifacts" / ticket.ticket_id,
            summary=turn.summary,
        )

    async def _verify(self, ticket: TicketRecord, turn: _Turn) -> CandidateEvidence | None:
        tid, sha = ticket.ticket_id, ticket.base_sha
        config = self.config.worker
        manager = self.worktree_manager
        if self._ticket(tid).status != TicketStatus.RUNNING:
            return None
        ticket = self.store.update_ticket(tid, status=TicketStatus.VERIFYING)
        self._heartbeat(turn, phase="verifying", cost_usd=ticket.cost_usd, total_tokens=ticket.total_tokens)
        if config.use_worktree_isolation:
            patch, files, path, digest = await run_git_operation(
                manager.extract_patch,
                tid,
                Path(ticket.repair_worktree),
                sha,
            )
        else:
            patch, files, path, digest = await run_git_operation(manager.snapshot_repo, tid, sha)
        if self._ticket(tid).status != TicketStatus.VERIFYING:
            return None
        # Git 快照也覆盖通过 exec 或自定义执行器写入的文件。
        touched = tuple(dict.fromkeys((*turn.heartbeat.touched_files, *files)))
        self._heartbeat(turn, touched_files=touched)
        if self.on_progress:
            self.on_progress(ticket, turn.heartbeat)
            if self._ticket(tid).status != TicketStatus.VERIFYING:
                return None
        if not patch.strip():
            return None
        evidence = await manager.verify_in_clean_worktree(
            tid,
            sha,
            patch,
            ticket.acceptance_commands or config.acceptance_commands,
            timeout_seconds=config.verifier_timeout_seconds,
            command_runner=self.command_runner,
        )
        if self._ticket(tid).status != TicketStatus.VERIFYING:
            return None
        evidence = replace(
            evidence,
            changed_files=files,
            patch_path=str(path),
            patch_sha256=digest,
            cost_usd=ticket.cost_usd,
            total_tokens=ticket.total_tokens,
        )
        previous = ticket.evidence
        stagnant = 0
        if evidence.exit_code and previous and previous.exit_code:
            same_patch = bool(digest) and digest == previous.patch_sha256
            failure = " ".join(evidence.log_excerpt.split())
            same_failure = (
                bool(failure)
                and evidence.exit_code == previous.exit_code
                and failure == " ".join(previous.log_excerpt.split())
            )
            if same_patch or same_failure:
                # 第一次失败只提供基线。首次重复时已连续两次没有改善。
                stagnant = max(1, turn.heartbeat.stagnant_verifications) + 1
        self._heartbeat(turn, stagnant_verifications=stagnant)
        if self.on_progress and stagnant:
            self.on_progress(ticket, turn.heartbeat)
            if self._ticket(tid).status == TicketStatus.BLOCKED:
                # 熔断绕过 _finish_verification，仍保留触发停滞的最后一次验收证据。
                self.store.update_ticket(tid, evidence=evidence, attempt_count=ticket.attempt_count + 1)
        return evidence

    def _finish_verification(
        self, ticket: TicketRecord, turn: _Turn, evidence: CandidateEvidence | None
    ) -> TicketRecord | None:
        tid = ticket.ticket_id
        if evidence is None:
            turn.receipt_kind = ReceiptKind.FAILED
            return self.store.update_ticket(
                tid,
                status=TicketStatus.BLOCKED,
                evidence=None,
                blocked_reason="empty_patch",
                result_summary="没有可验收的改动",
            )
        if evidence.exit_code == 0:
            seen = ticket.metadata.get("reported_patch_sha256s", [])
            if evidence.patch_sha256 in seen:
                turn.receipt_kind = ReceiptKind.ACKNOWLEDGED
            else:
                seen = [*seen, evidence.patch_sha256]
            if (
                ticket.evidence
                and evidence.patch_sha256 == ticket.evidence.patch_sha256
                and ticket.evidence.exit_code == 0
            ):
                turn.artifact = self.store.get_latest_artifact(tid)
                turn.summary = ticket.result_summary
                turn.receipt_kind = ReceiptKind.ACKNOWLEDGED
            elif turn.full_text:
                turn.artifact = self._save_artifact(ticket, turn)
            return self.store.update_ticket(
                tid,
                status=TicketStatus.CANDIDATE_READY,
                evidence=evidence,
                result_summary=turn.summary,
                metadata={**ticket.metadata, "reported_patch_sha256s": seen},
            )
        attempts = ticket.attempt_count + 1
        retry = attempts < self.config.worker.max_repair_attempts and not self._closed
        ticket = self.store.update_ticket(
            tid,
            status=TicketStatus.DISPATCHED if retry else TicketStatus.VERIFICATION_FAILED,
            attempt_count=attempts,
            evidence=evidence,
            result_summary="独立验收失败",
        )
        if not retry:
            turn.receipt_kind = ReceiptKind.FAILED
            return ticket
        self.store.append_ticket_event(
            tid,
            f"verifier:{attempts}",
            TicketEventRole.VERIFIER_FEEDBACK,
            f"独立验收未通过 (exit={evidence.exit_code})，请继续修正。\n{evidence.log_excerpt}",
        )
        self._submit(ticket)
        return None

    @trace.instrument("keeper.worker", extract=semconv.keeper_worker)
    async def _notify(self, ticket: TicketRecord, turn: _Turn, duration_ms: float) -> None:
        evidence = ticket.evidence
        if self.on_receipt:
            await self.on_receipt(
                WorkerCompletionReceipt(
                    ticket_id=ticket.ticket_id,
                    status=ticket.status,
                    summary=ticket.result_summary,
                    changed_files=evidence.changed_files if evidence else (),
                    exit_code=evidence.exit_code if evidence else None,
                    patch_path=evidence.patch_path if evidence else "",
                    cost_usd=ticket.cost_usd,
                    total_tokens=ticket.total_tokens,
                    duration_ms=duration_ms,
                    error=ticket.blocked_reason or None,
                    receipt_kind=turn.receipt_kind,
                    artifact_version=turn.artifact.version if turn.artifact else None,
                    artifact_sha256=turn.artifact.sha256 if turn.artifact else "",
                    question=(turn.context.question or turn.full_text)
                    if turn.receipt_kind == ReceiptKind.CLARIFICATION_NEEDED
                    else "",
                )
            )

    async def aclose(self) -> None:
        self._closed = True
        active = self.active_ticket_ids()
        await self._scheduler.shutdown(grace=0)
        for tid in active:
            self.store.finish_read_events(tid, replay=True)
            if self._ticket(tid).status in (TicketStatus.DISPATCHED, TicketStatus.RUNNING, TicketStatus.VERIFYING):
                self.store.update_ticket(tid, status=TicketStatus.INTERRUPTED_RECOVERABLE, blocked_reason="shutdown")
        await self._runner.aclose()
        if self._owns_efficiency:
            self.call_efficiency.close()
        self._lanes.clear()
        self._locks.clear()
        self._turns.clear()
        self._wakeups.clear()
        self._previous_status.clear()
