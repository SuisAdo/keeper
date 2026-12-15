"""Run the actual Keeper command tree against an isolated on-disk database."""

from __future__ import annotations

import asyncio
import hashlib
import json
from unittest.mock import AsyncMock, Mock

import pytest
from typer.testing import CliRunner

from keeper.cli.commands import app
from keeper.config.keeper import KeeperConfig
from keeper.config.paths import RuntimePaths
from keeper.orchestrator import CandidateEvidence, ForgeIssueRef, KeeperService, OrchestratorStore, TicketStatus
from keeper.utils.portable_lock import LockTimeoutError


@pytest.fixture
def cli(tmp_path):
    runner = CliRunner()

    def invoke(*args, code=0):
        result = runner.invoke(app, [*args, "--workspace", str(tmp_path), "--json"])
        assert result.exit_code == code, (result.output, result.exception)
        return json.loads(result.stdout)

    return invoke


def test_status_observe_auto_off_and_permissions(cli, tmp_path):
    assert cli("status")["events_total"] == 0
    observed = cli("emit", "--mode", "observe", "--text", "app crash")
    assert observed["processing_status"] == "observed"
    assert observed["would_accept"] and observed["ticket_id"] is None
    assert observed["decision"]["action"] == "observe_log"
    assert cli("emit", "--mode", "off", "--text", "/fix issue")["processing_status"] == "dropped"
    denied = cli("emit", "--mode", "auto", "--text", "/fix issue", "--role", "contributor")
    assert denied["processing_status"] == "denied"
    assert denied["decision"]["reason"] == "maintainer_required"
    assert cli("tickets", "list") == []
    routed = cli("emit", "--mode", "auto", "--role", "maintainer", "--text", "/fix bad calculation")
    tid = routed["ticket_id"]
    assert routed["processing_status"] == "routed" and tid
    (ticket,) = cli("tickets", "list", "--status", "open", "--limit", "1")
    assert ticket["ticket_id"] == tid and ticket["kind"] == "code_fix"
    assert ticket["goal"] == "bad calculation"
    assert cli("tickets", "list", "--status", "cancelled") == []
    followup = cli("emit", "--text", "details")
    assert followup["processing_status"] == "bypassed" and followup["ticket_id"] == tid
    stats = cli("status")
    assert stats["tickets_by_status"] == {"open": 1}
    assert stats["events_total"] == stats["policy_audits_total"] == 5
    assert stats["active_subscriptions"] == 1
    with OrchestratorStore(tmp_path / "keeper.db") as db:
        assert db.get_event(routed["event_id"])["ticket_id"] == tid
        assert len(db.list_policy_audits(policy_mode="auto")) == 2


def test_show_verify_and_approve_local_patch(cli, tmp_path):
    tid = cli("emit", "--role", "maintainer", "--text", "/fix calc", "--thread", "thread-x")["ticket_id"]
    assert "candidate_ready" in cli("tickets", "approve", tid, code=1)["error"]
    patch = tmp_path / "candidate.patch"
    evidence = CandidateEvidence(
        "abc123",
        patch_path=str(patch),
        changed_files=("calc.py",),
        exit_code=0,
        patch_sha256=hashlib.sha256(b"verified").hexdigest(),
    )
    with OrchestratorStore(tmp_path / "keeper.db") as store:
        store.update_ticket(tid, status=TicketStatus.CANDIDATE_READY, evidence=evidence, total_tokens=12, cost_usd=0.25)
        store.bind_subscription("thread-y", tid)
    shown = cli("tickets", "show", tid)
    assert shown["subscriptions"] == ["thread-x", "thread-y"]
    assert shown["evidence"] == evidence.to_dict()
    assert cli("status")["total_tokens"] == 12 and cli("status")["total_cost_usd"] == 0.25
    patch.write_bytes(b"tampered")
    assert cli("tickets", "approve", tid, code=1)["error"]
    assert cli("tickets", "show", tid)["status"] == "candidate_ready"
    patch.write_bytes(b"verified")
    assert cli("tickets", "approve", tid)["status"] == "approved_delivered"
    assert cli("tickets", "show", tid)["subscriptions"] == []
    assert cli("status")["active_subscriptions"] == 0
    assert cli("tickets", "approve", tid, code=1)["error"]
    assert cli("tickets", "cancel", tid, code=1)["error"]


def test_forge_approval_and_custom_store(cli, tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "orchestrator": {
                    "stateDbFilename": "custom.db",
                    "policy": {"maintainers": ["admin"]},
                    "forge": {"provider": "github", "repo": "demo/test"},
                }
            }
        )
    )
    create = AsyncMock(return_value=ForgeIssueRef("demo/test", 42, "https://example.org/42"))
    monkeypatch.setattr("keeper.orchestrator.GitHubForgeAdapter.create_issue", create)
    options = ("--config", str(config))
    tid = cli("emit", "--actor", "admin", "--kind", "command.slash", "--text", "/issue cache", *options)["ticket_id"]
    with OrchestratorStore(tmp_path / "custom.db") as store:
        store.update_ticket(tid, status=TicketStatus.CANDIDATE_READY, result_summary="cache draft")
    approved = cli("tickets", "approve", tid, *options)
    assert approved["external_ref"]["number"] == 42
    create.assert_awaited_once_with("demo/test", "cache", "cache draft")
    assert not (tmp_path / "keeper.db").exists()


@pytest.mark.parametrize("status", ["blocked", "verification_failed", "interrupted_recoverable"])
def test_resume_and_cancel(cli, tmp_path, status):
    tid = cli(
        "emit",
        "--mode",
        "auto",
        "--kind",
        "ci.failed",
        "--text",
        "job",
        "--channel",
        "test",
        "--chat-id",
        "r",
        "--actor",
        "admin",
    )["ticket_id"]
    assert cli("tickets", "resume", tid, code=1)["error"]
    with OrchestratorStore(tmp_path / "keeper.db") as db:
        db.update_ticket(tid, status=TicketStatus(status), blocked_reason="failure")
    resumed = cli("tickets", "resume", tid, "--guidance", "inspect logs")
    assert resumed["status"] == "open"
    shown = cli("tickets", "show", tid)
    assert shown["metadata"]["event_id"] and shown["metadata"]["resume_guidance"] == "inspect logs"
    assert not shown["blocked_reason"] and shown["subscriptions"] == ["test:r"]
    assert cli("tickets", "cancel", tid)["status"] == "cancelled"
    assert cli("tickets", "show", tid)["subscriptions"] == []
    assert cli("tickets", "resume", tid, code=1)["error"]


@pytest.mark.parametrize("command", ["show", "approve", "cancel", "resume"])
def test_unknown_ticket(cli, command):
    assert "Unknown ticket" in cli("tickets", command, "T-missing", code=1)["error"]


def test_input_errors_and_rich_output(cli, tmp_path):
    assert cli("tickets", "list", "--status", "bogus", code=1)["error"]
    assert cli("status", "--config", str(tmp_path / "missing"), code=1)["error"]
    runner = CliRunner()
    for args in (["emit", "--text", "x", "--role", "system"], ["tickets", "list", "--limit", "0"]):
        assert runner.invoke(app, args).exit_code == 2
    result = runner.invoke(app, ["status", "--workspace", str(tmp_path)])
    assert result.exit_code == 0 and "events_total" in result.stdout


def test_start_interrupt_closes_service(monkeypatch):
    service = Mock()
    service.start = AsyncMock(side_effect=KeyboardInterrupt())
    service.stop = AsyncMock()
    build = Mock(return_value=service)
    monkeypatch.setattr(KeeperService, "build", build)
    monkeypatch.setattr("keeper.cli._helpers.make_provider", lambda config: None)
    result = CliRunner().invoke(app, ["start", "--mode", "off", "--webhook-port", "0"])
    assert result.exit_code == 0
    assert build.call_args.args[1].orchestrator.policy.mode == "off"
    assert build.call_args.kwargs["webhook_port"] == 0
    service.stop.assert_awaited_once()


async def test_running_service_consumes_resume_and_cancel_once(cli, tmp_path):
    keeper = KeeperConfig()
    keeper.orchestrator.webhook.enabled = False
    paths = RuntimePaths(tmp_path, tmp_path)
    event = await asyncio.to_thread(cli, "emit", "--role", "maintainer", "--text", "/issue sample")
    tid = event["ticket_id"]
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def execute(ticket, req, emit, drain):
        assert ticket.ticket_id == tid and "more detail" in req.text
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    service = KeeperService.build(keeper.base, keeper, paths, None, worker_executor=execute)
    service.store.update_ticket(tid, status=TicketStatus.BLOCKED)
    cli("tickets", "resume", tid, "--guidance", "more detail")
    await service.start()
    try:
        await asyncio.wait_for(started.wait(), 3)
        other = KeeperService.build(keeper.base, keeper, paths, None)
        with pytest.raises(LockTimeoutError):
            await other.start()
        assert service.store.get_ticket(tid).status == TicketStatus.RUNNING
        assert cli("tickets", "cancel", tid)["status"] == "cancelled"
        await asyncio.wait_for(cancelled.wait(), 3)
        assert service.store.get_ticket(tid).status == TicketStatus.CANCELLED
        assert service.store.get_heartbeat(tid) is None
    finally:
        await service.stop()
