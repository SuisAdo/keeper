"""按工单持有 AgentLoop，Spine Lane 独占一次修复、验收与重试的顺序。"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING
from weakref import WeakValueDictionary

from loguru import logger

from keeper.call_efficiency import CallEfficiency, CallEfficiencyProvider, CallRecord
from keeper.call_efficiency.pricing import estimate_cost_usd
from keeper.config.keeper import OrchestratorConfig
from keeper.providers.base import LLMProvider
from keeper.security.trust import wrap_untrusted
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
    TicketKind,
    TicketRecord,
    TicketStatus,
    TriggerEvent,
    WorkerCompletionReceipt,
    WorkerHeartbeat,
)
from ..pipeline import format_untrusted_event_prompt
from ..store import OrchestratorStore
from .worktree_isolation import CommandRunner, TicketWorktreeManager, run_git_operation

if TYPE_CHECKING:
    from keeper.agent.loop import AgentLoop

WorkerExecutor = Callable[[TicketRecord, TurnRequest, Emit, Drain], Awaitable[TurnOutcome | str]]
ReceiptCallback = Callable[[WorkerCompletionReceipt], Awaitable[None]]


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
            if self.executor:
                result = await self.executor(ticket, req, emit, drain)
                if isinstance(result, str):
                    await emit(Text(result))
                    return TurnOutcome(Usage(0, 0, 0), explicit_reply=True)
                if not isinstance(result, TurnOutcome):
                    raise TypeError("worker_executor must return text or TurnOutcome")
                return result
            return await self._agent(ticket).run_turn(req, emit, drain, stream=False)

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
    summary: str = ""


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
        self._lanes: dict[str, str] = {}
        self._turns: dict[str, _Turn] = {}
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
    ) -> TurnHandle:
        async with self.ticket_lock(ticket_id):
            ticket = self._workable(ticket_id)
            key = ticket.worker_session_key
            if not self._scheduler.has_pending_or_running(key):
                ticket = await self._prepare(ticket)
            busy = BusyPolicy.INJECT if inject and self._scheduler.has_inflight(key) else BusyPolicy.APPEND
            return self._submit(ticket, prompt, source=source, busy=busy)

    def _submit(
        self,
        ticket: TicketRecord,
        prompt: str | None,
        *,
        source: Source | None = None,
        busy: BusyPolicy = BusyPolicy.APPEND,
    ) -> TurnHandle:
        key = ticket.worker_session_key
        if self._lanes.setdefault(key, ticket.ticket_id) != ticket.ticket_id:
            raise ValueError("Worker session already belongs to another ticket")
        if not self._scheduler.has_pending_or_running(key):
            self.store.update_ticket(ticket.ticket_id, status=TicketStatus.DISPATCHED, blocked_reason="", evidence=None)
        source = source or Source(
            ticket.source_channel,
            ticket.source_chat_id,
            ticket.requester_id,
            ChatType.GROUP,
            extras={"thread_key": ticket.source_thread_key},
        )
        objective = {
            TicketKind.CODE_FIX: "修改工作区中的代码，保留改动供独立验收。不要提交、推送或改动验收条件。",
            TicketKind.ISSUE_DRAFT: "只读分析，输出待维护者确认的 Issue 草稿。",
            TicketKind.QA: "只读分析并简短回答问题。",
        }[ticket.kind]
        # SUBAGENT 的首条 user 消息不由 AgentLoop 持久化，唤醒和重试时也携带原始目标。
        text = f"{objective}\n{wrap_untrusted(ticket.goal, source='ticket goal')}"
        if prompt:
            text += "\n" + prompt
        return self._scheduler.submit(
            TurnRequest(origin=Origin.SUBAGENT, source=source, text=text, conversation=key, busy=busy)
        )

    async def submit_subscribed_event(self, ticket_id: str, event: TriggerEvent) -> TurnHandle:
        prompt = "同一话题的补充信息\n" + format_untrusted_event_prompt(event)
        return await self._enqueue(ticket_id, prompt, inject=True)

    def resume_ticket(self, ticket_id: str, guidance: str = "") -> TurnHandle:
        ticket = self._workable(ticket_id)
        if self.ticket_lock(ticket_id).locked():
            raise ValueError("Ticket is being prepared or delivered")
        busy = BusyPolicy.INJECT if self.has_inflight(ticket_id) else BusyPolicy.APPEND
        return self._submit(ticket, wrap_untrusted(guidance, source="guidance"), busy=busy)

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

    def _tool_event(self, turn: _Turn, event: ToolEvent) -> None:
        hb = turn.heartbeat
        signature, count = hb.last_error_signature, hb.consecutive_tool_errors
        if event.phase == ToolPhase.COMPLETE:
            if event.failed:
                current = f"{event.name}:{event.result_preview[:80]}"
                count = count + 1 if current == signature else 1
                signature = current
            else:
                signature, count = "", 0
        # 验收前的巡检也需要看到本轮模型用量。快照不入账，终态仍只累加一次。
        cost, tokens = self._turn_usage(turn)
        ticket = self._ticket(hb.ticket_id)
        if ticket.status != TicketStatus.RUNNING:
            return
        self._heartbeat(
            turn,
            cost_usd=ticket.cost_usd + cost,
            total_tokens=ticket.total_tokens + tokens,
            last_tool_name=event.name,
            last_error_signature=signature,
            consecutive_tool_errors=count,
            iteration=hb.iteration + int(event.phase == ToolPhase.START),
        )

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
            self.store.update_ticket(tid, status=TicketStatus.RUNNING, blocked_reason="", evidence=None)
            hb = WorkerHeartbeat(
                tid, key, "running", time.time(), cost_usd=ticket.cost_usd, total_tokens=ticket.total_tokens
            )
            calls = self.call_efficiency.records
            self._turns[key] = _Turn(hb, calls[-1] if calls else None)
            self.store.upsert_heartbeat(hb)
        elif isinstance(event, ToolEvent):
            self._tool_event(self._turns[key], event)
        elif isinstance(event, Text):
            self._turns[key].summary = event.content.strip()[:560]
        else:
            turn = self._turns.pop(key)
            failed = isinstance(event, TurnFailed)
            ticket = self._account(turn, Usage(0, 0, 0) if failed else event.usage)
            # 取消后的 TurnFailed 晚于 Watchdog 写入，不能覆盖熔断状态和原因。
            if ticket.status != TicketStatus.RUNNING:
                self.release_ticket(ticket)
                return
            if failed and event.cancelled:
                self.store.update_ticket(tid, status=TicketStatus.INTERRUPTED_RECOVERABLE, blocked_reason="interrupted")
                return
            try:
                if failed:
                    ticket = self.store.update_ticket(
                        tid,
                        status=TicketStatus.BLOCKED,
                        blocked_reason="worker_error",
                        result_summary="Worker 运行失败",
                    )
                elif ticket.kind == TicketKind.CODE_FIX:
                    # TurnEnded 在 Scheduler 释放槽位后到达。验收也必须受后台并发上限约束。
                    async with self._pools.for_origin(Origin.SUBAGENT):
                        ticket = await self._verify(ticket, turn)
                    if ticket is None:
                        return
                else:
                    status = TicketStatus.COMPLETED if ticket.kind == TicketKind.QA else TicketStatus.CANDIDATE_READY
                    ticket = self.store.update_ticket(tid, status=status, result_summary=turn.summary)
            except asyncio.CancelledError:
                if self._ticket(tid).status in (TicketStatus.RUNNING, TicketStatus.VERIFYING):
                    self.store.update_ticket(
                        tid, status=TicketStatus.INTERRUPTED_RECOVERABLE, blocked_reason="interrupted"
                    )
                raise
            except Exception:
                logger.exception("Orchestrator verification failed for {}", tid)
                if self._ticket(tid).status not in (TicketStatus.RUNNING, TicketStatus.VERIFYING):
                    return
                ticket = self.store.update_ticket(
                    tid,
                    status=TicketStatus.BLOCKED,
                    blocked_reason="verifier_error",
                    result_summary="验收环境异常",
                )
            self._heartbeat(turn, phase=ticket.status.value, cost_usd=ticket.cost_usd, total_tokens=ticket.total_tokens)
            self.release_ticket(ticket)
            await self._notify(ticket, 0.0 if failed else event.latency_ms)

    async def _verify(self, ticket: TicketRecord, turn: _Turn) -> TicketRecord | None:
        tid, sha = ticket.ticket_id, ticket.base_sha
        config = self.config.worker
        manager = self.worktree_manager
        if self._ticket(tid).status != TicketStatus.RUNNING:
            return None
        self.store.update_ticket(tid, status=TicketStatus.VERIFYING)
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
        if not patch.strip():
            return self.store.update_ticket(
                tid,
                status=TicketStatus.BLOCKED,
                blocked_reason="empty_patch",
                result_summary="没有可验收的改动",
            )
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
        if evidence.exit_code == 0:
            return self.store.update_ticket(
                tid,
                status=TicketStatus.CANDIDATE_READY,
                evidence=evidence,
                result_summary=turn.summary,
            )
        attempts = ticket.attempt_count + 1
        retry = attempts < config.max_repair_attempts and not self._closed
        ticket = self.store.update_ticket(
            tid,
            status=TicketStatus.DISPATCHED if retry else TicketStatus.VERIFICATION_FAILED,
            attempt_count=attempts,
            evidence=evidence,
            result_summary="独立验收失败",
        )
        if not retry:
            return ticket
        detail = wrap_untrusted(evidence.log_excerpt, source="verifier output")
        self._submit(ticket, f"独立验收未通过 (exit={evidence.exit_code})，请继续修正。\n{detail}")
        return None

    @trace.instrument("keeper.worker", extract=semconv.keeper_worker)
    async def _notify(self, ticket: TicketRecord, duration_ms: float) -> None:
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
                )
            )

    async def aclose(self) -> None:
        self._closed = True
        active = self.active_ticket_ids()
        await self._scheduler.shutdown(grace=0)
        for tid in active:
            if self._ticket(tid).status in (TicketStatus.DISPATCHED, TicketStatus.RUNNING, TicketStatus.VERIFYING):
                self.store.update_ticket(tid, status=TicketStatus.INTERRUPTED_RECOVERABLE, blocked_reason="shutdown")
        await self._runner.aclose()
        if self._owns_efficiency:
            self.call_efficiency.close()
        self._lanes.clear()
        self._locks.clear()
        self._turns.clear()
