"""Orchestrator 独立宿主。在运行中的事件循环内装配，不依赖 Gateway。"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import uuid
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import Any

from loguru import logger

from keeper.channels.manager import ChannelManager
from keeper.channels.outlet import ChannelOutletAdapter
from keeper.config.keeper import KeeperConfig, OrchestratorConfig
from keeper.config.paths import RuntimePaths
from keeper.config.schema import Config
from keeper.proactive_engine.schedulers.cron.service import CronService
from keeper.proactive_engine.schedulers.cron.types import CronJob
from keeper.providers.base import LLMProvider
from keeper.spine import TurnRequest
from keeper.spine._barrier import finish_barrier
from keeper.spine.delivery import DeliveryHub
from keeper.utils.portable_lock import file_lock

from .forge import ForgeAdapter, GiteeForgeAdapter, GitHubForgeAdapter, WebhookIngressServer
from .models import ActorRole, EventKind, EventSourceKind, TicketStatus, TriggerEvent, WorkerCompletionReceipt
from .pipeline import EventAdmissionFilter, EventBus, OrchestratorPolicyGate
from .router import OrchestratorRouter
from .store import OrchestratorStore
from .watchdog import OrchestratorWatchdog, WatchdogAction
from .worker import CommandRunner, TicketWorktreeManager, WorkerExecutor, WorkerPool


def turn_request_to_trigger_event(req: TurnRequest) -> TriggerEvent:
    source = req.source
    channel, chat_id, extras = source.channel, source.chat_id, source.extras
    tid = extras.get("root_id") or extras.get("thread_id")
    thread = f"{channel}:{chat_id}:thread:{tid}" if tid else req.conversation or f"{channel}:{chat_id}"
    # Intake 把平台消息 ID 放在 extras，直接构造的 TurnRequest 也可能单独指定。
    message_id = str(req.message_id or extras.get("message_id") or "").strip() or None
    if message_id:
        key = f"{channel}:{message_id}"
    else:
        identity = [
            chat_id,
            thread,
            source.sender_id,
            req.text,
            [item.path for item in req.media],
            extras.get("timestamp") or extras.get("create_time"),
        ]
        digest = hashlib.sha256(json.dumps(identity, default=str).encode()).hexdigest()
        key = f"{channel}:content:{digest}"
    mentioned = str(extras.get("mentioned_bot", False)).lower() in {"true", "1", "yes"}
    return TriggerEvent(
        event_id=uuid.uuid5(uuid.NAMESPACE_URL, key).hex,
        idempotency_key=key,
        source_kind=EventSourceKind.IM,
        event_kind=EventKind.SLASH_COMMAND if req.text.lstrip().startswith("/") else EventKind.IM_MESSAGE,
        channel=channel,
        chat_id=chat_id,
        thread_key=thread,
        actor_id=source.sender_id,
        raw_text=req.text,
        message_id=message_id,
        payload={"chat_type": str(source.chat_type), "mentioned_bot": mentioned},
    )


@dataclass
class KeeperService:
    config: OrchestratorConfig
    store: OrchestratorStore
    admission: EventAdmissionFilter
    policy: OrchestratorPolicyGate
    event_bus: EventBus
    forge_adapters: dict[str, ForgeAdapter]
    worktree_manager: TicketWorktreeManager
    worker_pool: WorkerPool
    router: OrchestratorRouter
    watchdog: OrchestratorWatchdog
    webhook_server: WebhookIngressServer | None = None
    delivery_hub: DeliveryHub | None = None
    channel_manager: ChannelManager | None = None
    cron_service: CronService | None = None
    _locks: ExitStack = field(default_factory=ExitStack, init=False)
    _channels_task: asyncio.Task[None] | None = field(default=None, init=False)
    _controls: asyncio.Task[None] | None = field(default=None, init=False)
    _cron_tasks: set[asyncio.Task] = field(default_factory=set, init=False)
    _shutdown: asyncio.Task[None] | None = field(default=None, init=False)

    @classmethod
    def build(
        cls,
        config: Config,
        keeper_config: KeeperConfig,
        paths: RuntimePaths,
        provider: LLMProvider | None,
        *,
        channels: ChannelManager | None = None,
        cron: CronService | None = None,
        webhook_port: int | None = None,
        delivery_hub: DeliveryHub | None = None,
        worker_executor: WorkerExecutor | None = None,
        command_runner: CommandRunner | None = None,
    ) -> KeeperService:
        cfg = keeper_config.orchestrator
        db = paths.state / cfg.state_db_filename
        adapters: dict[str, ForgeAdapter] = {}
        for adapter in (GiteeForgeAdapter, GitHubForgeAdapter):
            selected = cfg.forge.provider == adapter.provider_name
            adapters[adapter.provider_name] = adapter(
                api_token=cfg.forge.api_token if selected else "",
                api_base=cfg.forge.api_base if selected else "",
            )
        if channels and delivery_hub is None:
            delivery_hub = DeliveryHub(send_max_retries=config.gateway.send_max_retries)
            for channel in channels.channels.values():
                delivery_hub.register(ChannelOutletAdapter(channel))

        store = OrchestratorStore(db)
        try:
            worktrees = TicketWorktreeManager(paths.workspace, paths.state)
            pool = WorkerPool(
                cfg,
                store,
                paths.workspace,
                paths.state,
                provider=provider,
                default_model=config.agents.defaults.model,
                worktree_manager=worktrees,
                worker_executor=worker_executor,
                command_runner=command_runner,
            )
            router = OrchestratorRouter(
                cfg,
                store,
                pool,
                provider=provider,
                default_model=config.agents.defaults.model,
                forge_adapter=adapters.get(cfg.forge.provider),
                delivery_hub=delivery_hub,
            )
            admission = EventAdmissionFilter(cfg.policy, store)
            policy = OrchestratorPolicyGate(cfg.policy)
            bus = EventBus(
                store,
                admission,
                policy,
                on_route=router.handle_event,
                on_direct_worker=router.handle_direct_worker,
                on_deny_reply=router.reply,
            )
            service = cls(
                config=cfg,
                store=store,
                admission=admission,
                policy=policy,
                event_bus=bus,
                forge_adapters=adapters,
                worktree_manager=worktrees,
                worker_pool=pool,
                router=router,
                watchdog=OrchestratorWatchdog(cfg.watchdog, store, pool),
                delivery_hub=delivery_hub,
                channel_manager=channels,
                cron_service=cron,
            )
            service.watchdog.on_alert = service._alert
            if cfg.webhook.enabled:
                service.webhook_server = WebhookIngressServer(
                    bus,
                    cfg.webhook,
                    port=webhook_port,
                    adapters=adapters,
                    stats_provider=service._health,
                )
            return service
        except BaseException:
            store.close()
            raise

    async def _alert(self, action: WatchdogAction) -> None:
        ticket = self.store.get_ticket(action.ticket_id)
        if ticket:
            await self.router.handle_worker_receipt(
                WorkerCompletionReceipt(
                    ticket.ticket_id,
                    ticket.status,
                    f"Watchdog: {action.kind}",
                    cost_usd=ticket.cost_usd,
                    total_tokens=ticket.total_tokens,
                )
            )

    async def _submit(self, req: TurnRequest) -> None:
        await self.event_bus.publish(turn_request_to_trigger_event(req))

    async def _on_job(self, job: CronJob) -> str | None:
        payload = job.payload
        thread = f"cron:{job.id}"
        key = f"{thread}:{job.state.next_run_at_ms or uuid.uuid4().hex}"
        event = TriggerEvent(
            event_id=uuid.uuid5(uuid.NAMESPACE_URL, key).hex,
            idempotency_key=key,
            source_kind=EventSourceKind.CRON,
            event_kind=EventKind.CRON_TICK,
            channel=payload.channel or "cron",
            chat_id=payload.to or job.id,
            thread_key=thread,
            actor_id="cron",
            actor_role=ActorRole.SYSTEM,
            title=job.name,
            raw_text=payload.message,
            payload={"job_id": job.id},
        )
        task = asyncio.create_task(self.event_bus.publish(event))
        self._cron_tasks.add(task)
        try:
            return (await task).ticket_id
        finally:
            self._cron_tasks.discard(task)

    async def _poll_controls(self) -> None:
        """只续跑 CLI 显式标记的 OPEN 工单，不执行离线 emit 产生的待处理工单。"""
        while True:
            try:
                active = set(self.worker_pool.active_ticket_ids())
                for tid in active:
                    ticket = self.store.get_ticket(tid)
                    if ticket and ticket.status == TicketStatus.CANCELLED:
                        self.worker_pool.cancel_ticket(tid)
                for ticket in self.store.list_tickets(status=TicketStatus.OPEN, limit=-1):
                    if "resume_guidance" in ticket.metadata and ticket.ticket_id not in active:
                        self.worker_pool.resume_ticket(ticket.ticket_id, guidance=ticket.metadata["resume_guidance"])
            except Exception:
                logger.exception("Orchestrator ticket control failed")
            await asyncio.sleep(1)

    async def start(self) -> None:
        if self._shutdown:
            raise RuntimeError("Orchestrator service is closed")
        if self._controls:
            return
        try:
            # 必须先独占这个数据库的宿主身份，避免把仍在工作的进程误判为崩溃。
            db = self.store.db_path
            self._locks.enter_context(file_lock(db.with_name(db.name + ".lock"), blocking=False))
            if self.watchdog.config.enabled:
                await self.watchdog.recover_on_startup()
                await self.watchdog.start()
            if self.webhook_server:
                await self.webhook_server.start()
            if self.channel_manager:
                for channel in self.channel_manager.channels.values():
                    channel.intake.set_submit(self._submit)
                self._channels_task = asyncio.create_task(self.channel_manager.start_all())
            if self.cron_service:
                self.cron_service.on_job = self._on_job
                await self.cron_service.start()
            self._controls = asyncio.create_task(self._poll_controls(), name="orchestrator-controls")
        except BaseException:
            await self.stop()
            raise

    async def stop(self) -> None:
        if self._shutdown is None:
            self._shutdown = asyncio.create_task(self._close())
        await finish_barrier(self._shutdown)

    async def _close(self) -> None:
        async def attempt(cleanup: Callable[[], object]) -> None:
            try:
                result = cleanup()
                if inspect.isawaitable(result):
                    await result
            except (Exception, asyncio.CancelledError):
                logger.exception(
                    "Orchestrator cleanup failed: {}", getattr(cleanup, "__name__", type(cleanup).__name__)
                )

        if self._controls:
            self._controls.cancel()
            await asyncio.gather(self._controls, return_exceptions=True)
        if self.channel_manager:
            await attempt(self.channel_manager.quiesce_intake)
        if self.cron_service:
            await attempt(self.cron_service.stop)
            self.cron_service.on_job = None
            for task in self._cron_tasks:
                task.cancel()
            await asyncio.gather(*self._cron_tasks, return_exceptions=True)
        if self.webhook_server:
            await attempt(self.webhook_server.stop)
        await attempt(self.watchdog.stop)
        await attempt(self.worker_pool.aclose)
        if self.delivery_hub:
            await attempt(self.delivery_hub.aclose)
        if self.channel_manager:
            await attempt(self.channel_manager.stop_all)
        if self._channels_task:
            self._channels_task.cancel()
            await asyncio.gather(self._channels_task, return_exceptions=True)
        await attempt(self.store.close)
        await attempt(self._locks.close)

    async def _health(self) -> dict[str, Any]:
        # Webhook 支持线程中的同步探针，Scheduler 的状态则只能在所属事件循环上读取。
        return self.status_snapshot()

    def status_snapshot(self) -> dict[str, Any]:
        return {
            "store": self.store.get_summary_stats(),
            "watchdog": self.watchdog.stats(),
            "active_ticket_ids": self.worker_pool.active_ticket_ids(),
            "router_llm_calls": self.router.router_llm_calls,
            "webhook_port": self.webhook_server.bound_port if self.webhook_server else None,
        }
