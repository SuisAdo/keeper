"""工单巡检与崩溃恢复。计数覆盖进程生命周期，动作历史有界。"""

from __future__ import annotations

import asyncio
import time
from collections import Counter, deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from loguru import logger

from keeper.config.keeper import OrchestratorWatchdogConfig
from keeper.tracing import semconv, trace

from .models import TicketRecord, TicketStatus, WorkerHeartbeat
from .store import OrchestratorStore
from .worker import WorkerPool

_IN_FLIGHT = (TicketStatus.DISPATCHED, TicketStatus.RUNNING, TicketStatus.VERIFYING)
_RECOVERY_GUIDANCE = "Recovered after process restart; inspect existing worktree/session state and continue."


@dataclass(frozen=True)
class WatchdogAction:
    kind: Literal["stall_timeout", "error_loop", "budget_exceeded", "orphan_recovered"]
    ticket_id: str
    reason: str
    timestamp: float
    details: dict[str, Any] = field(default_factory=dict)


class OrchestratorWatchdog:
    def __init__(
        self,
        config: OrchestratorWatchdogConfig,
        store: OrchestratorStore,
        worker_pool: WorkerPool,
        on_alert: Callable[[WatchdogAction], Awaitable[None]] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.config = config
        self.store = store
        self.worker_pool = worker_pool
        self.on_alert = on_alert
        self.clock = clock
        self.actions: deque[WatchdogAction] = deque(maxlen=512)
        self._counts: Counter[str] = Counter()
        self._task: asyncio.Task[None] | None = None

    def _record(self, action: WatchdogAction) -> None:
        self.actions.append(action)
        self._counts[action.kind] += 1

    async def recover_on_startup(self) -> list[WatchdogAction]:
        recovered = []
        for ticket in self.store.mark_orphans_recoverable(reason="process_restart"):
            tid = ticket.ticket_id
            action = WatchdogAction("orphan_recovered", tid, "process_restart", self.clock())
            self._record(action)
            recovered.append(action)
            # 旧进程的心跳不能用于判定重新排队的工单是否卡死。
            self.store.delete_heartbeat(tid)
            if self.config.auto_recover_on_startup and self.worker_pool is not None:
                try:
                    self.worker_pool.resume_ticket(tid, guidance=_RECOVERY_GUIDANCE)
                except Exception:
                    logger.exception("Could not resume orphan {}", tid)
        return recovered

    def _check(self, ticket: TicketRecord, hb: WorkerHeartbeat | None, now: float) -> WatchdogAction | None:
        cfg, tid = self.config, ticket.ticket_id
        cost = max(ticket.cost_usd, hb.cost_usd if hb else 0.0)
        tokens = max(ticket.total_tokens, hb.total_tokens if hb else 0)
        if cost > cfg.max_ticket_cost_usd or tokens > cfg.max_ticket_tokens:
            return WatchdogAction(
                "budget_exceeded", tid, "watchdog_budget_exceeded", now, {"cost_usd": cost, "total_tokens": tokens}
            )
        if hb and hb.consecutive_tool_errors >= cfg.max_consecutive_tool_errors:
            return WatchdogAction(
                "error_loop",
                tid,
                f"watchdog_error_loop:{hb.last_error_signature}",
                now,
                {"consecutive_tool_errors": hb.consecutive_tool_errors},
            )
        idle = now - (hb.last_heartbeat_at if hb else ticket.updated_at)
        if idle > cfg.stall_timeout_s:
            return WatchdogAction("stall_timeout", tid, "watchdog_stall_timeout", now, {"idle_s": idle})
        return None

    @trace.instrument("keeper.watchdog", extract=semconv.keeper_watchdog)
    async def inspect_once(self, now: float | None = None) -> list[WatchdogAction]:
        now = self.clock() if now is None else now
        actions = []
        # 按状态走索引，避免历史工单挤掉默认 100 条以外的在途工单。
        # 从读取到取消并写入终态之间不让出事件循环，告警统一在本轮熔断完成后发送。
        for status in _IN_FLIGHT:
            for ticket in self.store.list_tickets(status=status, limit=-1):
                tid = ticket.ticket_id
                action = self._check(ticket, self.store.get_heartbeat(tid), now)
                if action is None:
                    continue
                try:
                    self.worker_pool.cancel_ticket(tid)
                    self.store.update_ticket(
                        tid,
                        status=TicketStatus.INTERRUPTED_RECOVERABLE
                        if action.kind == "stall_timeout"
                        else TicketStatus.BLOCKED,
                        blocked_reason=action.reason,
                        restore_subscriptions=True,
                    )
                    self.store.delete_heartbeat(tid)
                except Exception:
                    logger.exception("Watchdog failed to interrupt {}", tid)
                    continue
                self._record(action)
                actions.append(action)
                logger.warning("Orchestrator watchdog {} for {}", action.kind, tid)
        if self.on_alert:
            for action in actions:
                try:
                    await self.on_alert(action)
                except Exception:
                    logger.exception("Watchdog alert failed for {}", action.ticket_id)
        return actions

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self.config.heartbeat_interval_s)
            try:
                await self.inspect_once()
            except Exception:
                logger.exception("Orchestrator watchdog inspection failed")

    async def start(self) -> None:
        if not self.config.enabled or (self._task and not self._task.done()):
            return
        if self.config.heartbeat_interval_s <= 0:
            raise ValueError("watchdog.heartbeat_interval_s must be positive")
        self._task = asyncio.create_task(self._run(), name="orchestrator-watchdog")

    async def stop(self) -> None:
        if self._task:
            task, self._task = self._task, None
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def stats(self) -> dict[str, Any]:
        return {
            "running": self._task is not None and not self._task.done(),
            "stall_timeout": self._counts["stall_timeout"],
            "error_loop": self._counts["error_loop"],
            "budget_exceeded": self._counts["budget_exceeded"],
            "orphan_recovered": self._counts["orphan_recovered"],
            "total_trips": self._counts.total() - self._counts["orphan_recovered"],
        }
