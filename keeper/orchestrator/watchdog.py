"""工单巡检与崩溃恢复。计数覆盖进程生命周期，动作历史有界。"""

from __future__ import annotations

import asyncio
import posixpath
import time
from collections import Counter, deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import PurePosixPath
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
    kind: Literal["stall_timeout", "error_loop", "budget_exceeded", "orphan_recovered", "goal_drift"]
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
        drift_evaluator: Callable[[TicketRecord, WorkerHeartbeat], Awaitable[str | None]] | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.worker_pool = worker_pool
        self.on_alert = on_alert
        self.clock = clock
        self.drift_evaluator = drift_evaluator
        self.actions: deque[WatchdogAction] = deque(maxlen=512)
        self._counts: Counter[str] = Counter()
        self._task: asyncio.Task[None] | None = None
        self._alerts: set[asyncio.Task[None]] = set()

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

    def _check_goal_drift(self, ticket: TicketRecord, hb: WorkerHeartbeat, now: float) -> WatchdogAction | None:
        cfg, tid = self.config, ticket.ticket_id
        scope = ticket.metadata.get("scope_paths")
        if cfg.enforce_scope_paths and scope:
            if isinstance(scope, str):
                scope = [scope]
            roots = [PurePosixPath(posixpath.normpath(p.replace("\\", "/"))) for p in scope if isinstance(p, str) and p]
            for name in hb.touched_files:
                path = PurePosixPath(posixpath.normpath(name.replace("\\", "/")))
                if roots and (".." in path.parts or not any(path.is_relative_to(root) for root in roots)):
                    return WatchdogAction(
                        "goal_drift", tid, "watchdog_goal_drift:scope_violation", now, {"path": name}
                    )
        repeats = cfg.max_repeated_action_cycles
        if hb.consecutive_tool_errors == 0 and repeats > 0:
            for size in (1, 2):
                length = size * repeats
                if len(hb.recent_actions) < length:
                    continue
                cycle = hb.recent_actions[-size:]
                if hb.recent_actions[-length:] == cycle * repeats:
                    return WatchdogAction(
                        "goal_drift", tid, "watchdog_goal_drift:action_cycle", now, {"cycle": cycle}
                    )
        if 0 < cfg.max_stagnant_verifications <= hb.stagnant_verifications:
            return WatchdogAction(
                "goal_drift", tid, "watchdog_goal_drift:verification_stagnation", now,
                {"stagnant_verifications": hb.stagnant_verifications},
            )
        return None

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
        if hb and (drift := self._check_goal_drift(ticket, hb, now)):
            return drift
        idle = now - (hb.last_heartbeat_at if hb else ticket.updated_at)
        if idle > cfg.stall_timeout_s:
            return WatchdogAction("stall_timeout", tid, "watchdog_stall_timeout", now, {"idle_s": idle})
        return None

    def _interrupt(self, action: WatchdogAction) -> bool:
        tid = action.ticket_id
        try:
            self.worker_pool.cancel_ticket(tid)
            self.store.update_ticket(
                tid,
                status=TicketStatus.INTERRUPTED_RECOVERABLE if action.kind == "stall_timeout" else TicketStatus.BLOCKED,
                blocked_reason=action.reason,
                restore_subscriptions=True,
            )
            self.store.delete_heartbeat(tid)
        except Exception:
            logger.exception("Watchdog failed to interrupt {}", tid)
            return False
        self._record(action)
        logger.warning("Orchestrator watchdog {} for {}", action.kind, tid)
        return True

    async def _alert(self, action: WatchdogAction) -> None:
        if self.on_alert:
            try:
                await self.on_alert(action)
            except Exception:
                logger.exception("Watchdog alert failed for {}", action.ticket_id)

    def _on_progress(self, ticket: TicketRecord, hb: WorkerHeartbeat) -> None:
        # 短轮次可能在下一次巡检前完成验收。就地熔断，告警独立于被取消的 Worker。
        action = self._check_goal_drift(ticket, hb, self.clock())
        if action and self._interrupt(action) and self.on_alert:
            task = asyncio.create_task(self._alert(action))
            self._alerts.add(task)
            task.add_done_callback(self._alerts.discard)

    @trace.instrument("keeper.watchdog", extract=semconv.keeper_watchdog)
    async def inspect_once(self, now: float | None = None) -> list[WatchdogAction]:
        now = self.clock() if now is None else now
        actions = []
        # 按状态走索引，避免历史工单挤掉默认 100 条以外的在途工单。
        # 默认巡检与写入终态之间不让出事件循环，自定义评估返回后需重新核对快照。
        for status in _IN_FLIGHT:
            for ticket in self.store.list_tickets(status=status, limit=-1):
                tid = ticket.ticket_id
                hb = self.store.get_heartbeat(tid)
                action = self._check(ticket, hb, now)
                if action is None and hb and self.drift_evaluator:
                    try:
                        reason = await self.drift_evaluator(ticket, hb)
                    except Exception:
                        logger.exception("Watchdog drift evaluation failed for {}", tid)
                        continue
                    if reason and self.store.get_heartbeat(tid) == hb:
                        reason = reason.removeprefix("watchdog_goal_drift:")
                        action = WatchdogAction("goal_drift", tid, f"watchdog_goal_drift:{reason}", now)
                if action and self.store.get_ticket(tid) == ticket and self._interrupt(action):
                    actions.append(action)
        for action in actions:
            await self._alert(action)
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
        self.worker_pool.on_progress = self._on_progress
        self._task = asyncio.create_task(self._run(), name="orchestrator-watchdog")

    async def stop(self) -> None:
        if self._task:
            self.worker_pool.on_progress = None
            task, self._task = self._task, None
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if self._alerts:
            await asyncio.gather(*self._alerts, return_exceptions=True)

    def stats(self) -> dict[str, Any]:
        return {
            "running": self._task is not None and not self._task.done(),
            "stall_timeout": self._counts["stall_timeout"],
            "error_loop": self._counts["error_loop"],
            "budget_exceeded": self._counts["budget_exceeded"],
            "goal_drift": self._counts["goal_drift"],
            "orphan_recovered": self._counts["orphan_recovered"],
            "total_trips": self._counts.total() - self._counts["orphan_recovered"],
        }
