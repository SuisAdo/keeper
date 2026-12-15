"""Orchestrator 宿主和离线管理命令。仅在调用子命令后加载运行时。"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

if TYPE_CHECKING:
    from keeper.config.keeper import KeeperConfig, OrchestratorConfig
    from keeper.config.paths import RuntimePaths
    from keeper.orchestrator import OrchestratorStore, TicketRecord, TriggerEvent

tickets_app = typer.Typer(help="List, inspect and manage tickets.")

Workspace = Annotated[Path | None, typer.Option("--workspace", "-w", help="Workspace directory")]
ConfigFile = Annotated[Path | None, typer.Option("--config", help="Path to config file")]
JsonOutput = Annotated[bool, typer.Option("--json", help="Write machine-readable JSON")]
Mode = Literal["off", "observe", "auto"]
Kind = Literal["im.message", "command.slash", "issue.opened", "ci.failed"]
Role = Literal["member", "contributor", "maintainer"]


def _resolve_store_path(
    config_file: Path | str | None,
    workspace: Path | str | None,
) -> tuple[KeeperConfig, RuntimePaths, Path]:
    from keeper.config.keeper import load_keeper_config
    from keeper.config.loader import set_config_path
    from keeper.config.paths import resolve_service_paths

    if config_file:
        path = Path(config_file).expanduser().resolve()
        if not path.is_file():
            raise ValueError(f"Config file not found: {path}")
        set_config_path(path)
    keeper_config = load_keeper_config()
    config = keeper_config.base
    if workspace:
        config.agents.defaults.workspace = str(workspace)
    paths = resolve_service_paths(config)
    return keeper_config, paths, paths.state / keeper_config.orchestrator.state_db_filename


def _json(data: Any) -> None:
    typer.echo(json.dumps(data, ensure_ascii=False))


def _display(title: str, data: dict[str, Any], as_json: bool) -> None:
    if as_json:
        _json(data)
        return
    table = Table(title=title)
    table.add_column("Field", style="cyan")
    table.add_column("Value", overflow="fold")
    for key, value in data.items():
        if isinstance(value, (dict, list, tuple)):
            value = json.dumps(value, indent=2, ensure_ascii=False)
        table.add_row(key, Text(str(value)))
    Console().print(table)


@contextmanager
def _errors(as_json: bool) -> Iterator[None]:
    try:
        yield
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
        if as_json:
            _json({"error": str(exc)})
        else:
            typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc


@contextmanager
def _database(
    config_file: Path | None,
    workspace: Path | None,
    as_json: bool,
) -> Iterator[tuple[OrchestratorStore, OrchestratorConfig, RuntimePaths]]:
    from keeper.orchestrator import OrchestratorStore

    with _errors(as_json):
        keeper_config, paths, db = _resolve_store_path(config_file, workspace)
        with OrchestratorStore(db) as store:
            yield store, keeper_config.orchestrator, paths


def _ticket(store: OrchestratorStore, ticket_id: str) -> TicketRecord:
    ticket = store.get_ticket(ticket_id)
    if ticket is None:
        raise ValueError(f"Unknown ticket: {ticket_id}")
    return ticket


def start(
    workspace: Workspace = None,
    mode: Mode | None = None,
    webhook_port: Annotated[int | None, typer.Option("--webhook-port", min=0, max=65535)] = None,
    config_file: ConfigFile = None,
    verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False,
) -> None:
    """Start the event-driven Keeper service."""
    from keeper.channels.manager import ChannelManager
    from keeper.cli._helpers import make_provider
    from keeper.orchestrator import KeeperService
    from keeper.proactive_engine.schedulers.cron.service import CronService

    async def run() -> None:
        keeper_config, paths, db = _resolve_store_path(config_file, workspace)
        config = keeper_config.base
        cfg = keeper_config.orchestrator
        if mode is not None:
            cfg.policy.mode = mode
        # 独立定时任务库，避免把 Gateway 或交互进程的普通提醒作为系统权限工单执行。
        service = KeeperService.build(
            config,
            keeper_config,
            paths,
            make_provider(config),
            channels=ChannelManager(config),
            cron=CronService(paths.state / "orchestrator" / "cron" / "jobs.json"),
            webhook_port=webhook_port,
        )
        try:
            await service.start()
            snapshot = service.status_snapshot()
            info = {"mode": cfg.policy.mode, "webhook_port": snapshot["webhook_port"], "database": str(db)}
            if verbose:
                info.update(snapshot)
            _display("Keeper running", info, False)
            await asyncio.Event().wait()
        finally:
            await service.stop()

    with _errors(False):
        try:
            asyncio.run(run())
        except KeyboardInterrupt:
            typer.echo("Keeper stopped.")


def status(workspace: Workspace = None, config_file: ConfigFile = None, as_json: JsonOutput = False) -> None:
    """Show Keeper status, configuration and persisted event and ticket totals."""
    from keeper.cli.status_commands import print_system_summary, system_summary
    from keeper.orchestrator import OrchestratorStore

    with _errors(as_json):
        config, paths, db = _resolve_store_path(config_file, workspace)
        system = system_summary(config, paths)
        # A first status check should not create a workspace or a database.
        with OrchestratorStore(db if db.exists() else ":memory:") as store:
            stats = store.get_summary_stats()
        info = {"mode": config.orchestrator.policy.mode, "database": str(db), **stats}
        if as_json:
            _json({**system, **info})
            return
        print_system_summary(system)
        _display("Orchestrator", info, False)


@tickets_app.command("list")
def list_tickets(
    status: str | None = None,
    limit: Annotated[int, typer.Option(min=1)] = 50,
    workspace: Workspace = None,
    config_file: ConfigFile = None,
    as_json: JsonOutput = False,
) -> None:
    """List recent tickets, optionally filtered by status."""
    from keeper.orchestrator import TicketStatus

    with _database(config_file, workspace, as_json) as (store, _, _):
        tickets = store.list_tickets(TicketStatus(status.lower()) if status else None, limit=limit)
        if as_json:
            _json([asdict(ticket) for ticket in tickets])
            return
        table = Table("Ticket", "Kind", "Status", "Title", "Tokens", "USD")
        for item in tickets:
            table.add_row(
                item.ticket_id,
                item.kind.value,
                item.status.value,
                Text(item.title),
                str(item.total_tokens),
                f"{item.cost_usd:.6f}",
            )
        Console().print(table)


@tickets_app.command()
def show(
    ticket_id: str,
    workspace: Workspace = None,
    config_file: ConfigFile = None,
    as_json: JsonOutput = False,
) -> None:
    """Inspect one ticket, its active threads and candidate evidence."""
    with _database(config_file, workspace, as_json) as (store, _, _):
        data = asdict(_ticket(store, ticket_id))
        data["subscriptions"] = store.list_ticket_subscriptions(ticket_id)
        heartbeat = store.get_heartbeat(ticket_id)
        data["heartbeat"] = asdict(heartbeat) if heartbeat else None
        _display(ticket_id, data, as_json)


@tickets_app.command()
def approve(
    ticket_id: str,
    workspace: Workspace = None,
    config_file: ConfigFile = None,
    as_json: JsonOutput = False,
) -> None:
    """Approve a verified patch or Issue draft and deliver locally or via Forge."""
    from keeper.orchestrator import OrchestratorRouter, TicketStatus, WorkerPool

    with _database(config_file, workspace, as_json) as (store, cfg, paths):
        ticket = _ticket(store, ticket_id)
        if ticket.status != TicketStatus.CANDIDATE_READY:
            raise ValueError(f"{ticket_id} is {ticket.status}, expected candidate_ready")

        async def deliver() -> str:
            pool = WorkerPool(cfg, store, paths.workspace, paths.state)
            try:
                return await OrchestratorRouter(cfg, store, pool).approve_ticket(ticket_id)
            finally:
                await pool.aclose()

        message = asyncio.run(deliver())
        delivered = _ticket(store, ticket_id)
        if delivered.status != TicketStatus.APPROVED_DELIVERED:
            raise ValueError(message)
        _display(
            "Approved",
            {
                "ticket_id": ticket_id,
                "status": delivered.status,
                "message": message,
                "external_ref": delivered.external_ref,
            },
            as_json,
        )


@tickets_app.command()
def cancel(
    ticket_id: str,
    workspace: Workspace = None,
    config_file: ConfigFile = None,
    as_json: JsonOutput = False,
    cleanup_worktree: Annotated[
        bool, typer.Option("--cleanup-worktree", help="Remove the idle repair worktree")
    ] = False,
) -> None:
    """Cancel a ticket and unsubscribe its threads."""
    from keeper.orchestrator import TERMINAL_TICKET_STATUSES, TicketStatus, TicketWorktreeManager

    with _database(config_file, workspace, as_json) as (store, _, paths):
        ticket = _ticket(store, ticket_id)
        if ticket.status in TERMINAL_TICKET_STATUSES:
            raise ValueError(f"{ticket_id} already closed ({ticket.status})")
        if cleanup_worktree and ticket.status in (
            TicketStatus.DISPATCHED,
            TicketStatus.RUNNING,
            TicketStatus.VERIFYING,
        ):
            raise ValueError("Cannot remove a worktree while its worker is active")
        ticket = store.update_ticket(ticket_id, status=TicketStatus.CANCELLED, blocked_reason="")
        store.delete_heartbeat(ticket_id)
        if cleanup_worktree and ticket.repair_worktree:
            TicketWorktreeManager(paths.workspace, paths.state).cleanup_repair_worktree(ticket_id)
        _display("Cancelled", {"ticket_id": ticket_id, "status": ticket.status}, as_json)


@tickets_app.command()
def resume(
    ticket_id: str,
    guidance: str = "",
    workspace: Workspace = None,
    config_file: ConfigFile = None,
    as_json: JsonOutput = False,
) -> None:
    """Reopen a recoverable, blocked or verification-failed ticket."""
    from keeper.orchestrator import TicketStatus

    with _database(config_file, workspace, as_json) as (store, _, _):
        ticket = _ticket(store, ticket_id)
        if ticket.status not in (
            TicketStatus.INTERRUPTED_RECOVERABLE,
            TicketStatus.BLOCKED,
            TicketStatus.VERIFICATION_FAILED,
        ):
            raise ValueError(f"Cannot resume {ticket_id} in state {ticket.status}")
        store.delete_heartbeat(ticket_id)
        ticket = store.update_ticket(
            ticket_id,
            status=TicketStatus.OPEN,
            blocked_reason="",
            restore_subscriptions=True,
            metadata={**ticket.metadata, "resume_guidance": guidance},
        )
        _display("Reopened", {"ticket_id": ticket_id, "status": ticket.status, "resume_guidance": guidance}, as_json)


async def _emit(store: OrchestratorStore, config: OrchestratorConfig, event: TriggerEvent) -> dict[str, Any]:
    from keeper.orchestrator import (
        AdmissionVerdict,
        EventAdmissionFilter,
        EventBus,
        OrchestratorPolicyGate,
        TicketKind,
    )

    async def route(event, admission, decision):
        # 离线探针不执行管理命令，也不派发 Worker。所有决策已经由 EventBus 审计。
        if admission.command and admission.command not in {"/fix", "/issue"}:
            return None
        if admission.command == "/fix" or admission.verdict == AdmissionVerdict.INFERRED_CANDIDATE:
            kind = TicketKind.CODE_FIX
        elif admission.command == "/issue":
            kind = TicketKind.ISSUE_DRAFT
        else:
            kind = TicketKind.QA
        goal = admission.command_args or event.raw_text
        ticket = await store.create_ticket_async(
            kind=kind,
            title=goal[:160],
            goal=goal,
            source_channel=event.channel,
            source_chat_id=event.chat_id,
            source_thread_key=event.thread_key,
            requester_id=event.actor_id,
            repo=config.forge.repo,
            metadata={"event_id": event.event_id},
        )
        return ticket.ticket_id

    async def direct(ticket_id, event, admission, decision):
        # 已订阅的补充消息由收件箱按 ticket_id 保存，无需在离线探针中启动会话。
        return None

    bus = EventBus(
        store,
        EventAdmissionFilter(config.policy, store),
        OrchestratorPolicyGate(config.policy),
        on_route=route,
        on_direct_worker=direct,
    )
    outcome = await bus.publish(event)
    return {
        **asdict(outcome),
        "mode": config.policy.mode,
        "admission_verdict": outcome.admission.verdict if outcome.admission else None,
        "policy_action": outcome.decision.action if outcome.decision else None,
        "would_accept": bool(outcome.decision and outcome.decision.would_accept),
    }


def emit(
    text: Annotated[str, typer.Option("--text")],
    kind: Kind = "im.message",
    thread: str | None = None,
    actor: str = "local",
    role: Role = "member",
    channel: str = "cli",
    chat_id: str = "local",
    mode: Mode | None = None,
    workspace: Workspace = None,
    config_file: ConfigFile = None,
    as_json: JsonOutput = False,
) -> None:
    """Exercise admission and policy locally, without model calls or remote delivery."""
    from keeper.orchestrator import ActorRole, EventKind, EventSourceKind, TriggerEvent

    with _database(config_file, workspace, as_json) as (store, cfg, _):
        if mode is not None:
            cfg.policy.mode = mode
        event_id = uuid.uuid4().hex
        source = EventSourceKind.FORGE_WEBHOOK if kind in ("issue.opened", "ci.failed") else EventSourceKind.IM
        event = TriggerEvent(
            event_id=event_id,
            idempotency_key=f"cli:{event_id}",
            source_kind=source,
            event_kind=EventKind(kind),
            channel=channel,
            chat_id=chat_id,
            thread_key=thread or f"{channel}:{chat_id}",
            actor_id=actor,
            actor_role=ActorRole(role),
            raw_text=text,
        )
        _display("Event result", asyncio.run(_emit(store, cfg, event)), as_json)
