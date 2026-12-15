"""Offline Orchestrator experiments. Only the provider responses and fault inputs are scripted."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

from loguru import logger

from benchmarks.keeperbench.canonical import canonical_digest
from benchmarks.keeperbench.isolation import temporary_workspace
from benchmarks.keeperbench.packs.orchestrator import ORCHESTRATOR_EXPERIMENT_SCHEMA
from keeper.config.keeper import OrchestratorConfig, OrchestratorPolicyConfig
from keeper.orchestrator import (
    AdmissionVerdict,
    EventAdmissionFilter,
    EventBus,
    EventKind,
    EventSourceKind,
    OrchestratorPolicyGate,
    OrchestratorRouter,
    OrchestratorStore,
    OrchestratorWatchdog,
    PolicyAction,
    TicketKind,
    TicketRecord,
    TicketStatus,
    TicketWorktreeManager,
    TriggerEvent,
    WorkerHeartbeat,
    WorkerPool,
)
from keeper.providers.base import LLMProvider, LLMResponse, ToolCallRequest
from keeper.spine import ToolEvent, ToolPhase
from keeper.tracing import context as trace_context

_DEFAULT_OUTPUT = Path(".keeper/evidence/keeperbench-orchestrator/report.json")
_SCOPE = {
    "schema": ORCHESTRATOR_EXPERIMENT_SCHEMA,
    "evidence_scope": "deterministic_local_orchestrator_benchmark",
    "positive_claim_eligible": False,
}


def _message(key: str, text: str, *, actor: str = "member", thread: str = "") -> TriggerEvent:
    return TriggerEvent(
        event_id=key,
        idempotency_key=f"delivery:{key}",
        source_kind=EventSourceKind.IM,
        event_kind=EventKind.SLASH_COMMAND if text.startswith("/") else EventKind.IM_MESSAGE,
        channel="feishu",
        chat_id="room",
        thread_key=thread or f"thread:{key}",
        actor_id=actor,
        raw_text=text,
        payload={"chat_type": "group"},
    )


def _traffic(count: int) -> list[tuple[str, TriggerEvent]]:
    if count < 10:
        raise ValueError("event_count must cover at least one ten-event mix")
    events = []
    for i in range(0, count, 10):
        command = _message(f"{i}-fix", "/fix incorrect total", actor="owner")
        echo = (
            _message(f"{i}-echo", "Bug in total", actor="bot")
            if i % 20 == 0
            else _message(f"{i}-echo", "[Keeper] Bug in total")
        )
        events.extend(
            [
                ("command", command),
                ("command", _message(f"{i}-issue", "/issue wrong total", actor="owner")),
                ("denied", _message(f"{i}-member", "/fix incorrect total")),
                (
                    "signal",
                    replace(
                        _message(f"{i}-ci", "build"),
                        source_kind=EventSourceKind.FORGE_WEBHOOK,
                        event_kind=EventKind.CI_FAILED,
                        channel="github",
                    ),
                ),
                (
                    "signal",
                    replace(
                        _message(f"{i}-issue-open", "question"),
                        source_kind=EventSourceKind.FORGE_WEBHOOK,
                        event_kind=EventKind.ISSUE_OPENED,
                        channel="gitee",
                    ),
                ),
                ("signal", _message(f"{i}-stack", "AssertionError: wrong total")),
                ("signal", _message(f"{i}-bug", "Bug in total")),
                ("noise", _message(f"{i}-chat", "Lunch at noon?")),
                ("echo", echo),
                # Change the event ID so that only the idempotency key identifies the replay.
                ("duplicate", replace(command, event_id=f"{i}-retry")),
            ]
        )
    return events[:count]


async def run_admission_and_policy_experiment(event_count: int = 2000) -> dict[str, Any]:
    traffic = _traffic(event_count)
    labels = {event.event_id: label for label, event in traffic}
    expected = Counter(labels.values())
    signals = {key for key, label in labels.items() if label == "signal"}
    commands = {key for key, label in labels.items() if label == "command"}
    unique = set(labels) - {key for key, label in labels.items() if label == "duplicate"}
    hits = Counter()
    correct = True
    for mode in ("observe", "auto"):
        routed: list[str] = []
        proactive: list[str] = []

        async def route(event, admission, decision):
            routed.append(event.event_id)
            if admission.verdict == AdmissionVerdict.INFERRED_CANDIDATE:
                proactive.append(event.event_id)

        config = OrchestratorPolicyConfig(mode=mode, maintainers=["owner"], bot_actor_ids=["bot"])
        with OrchestratorStore(":memory:") as store:
            bus = EventBus(store, EventAdmissionFilter(config, store), OrchestratorPolicyGate(config), on_route=route)
            for label, event in traffic:
                outcome = await bus.publish(event)
                if label == "duplicate":
                    hits[label] += int(outcome.duplicate and outcome.processing_status == "duplicate")
                elif label == "echo":
                    hits[label] += int(
                        outcome.processing_status == "dropped" and outcome.admission.reason == "self_echo"
                    )
                elif label == "denied":
                    hits[label] += int(
                        outcome.processing_status == "denied" and outcome.decision.reason == "maintainer_required"
                    )
                elif label == "noise":
                    correct &= outcome.processing_status == "dropped"

            inbox = {row["event_id"] for row in store.list_events(limit=-1)}
            audits = store.list_policy_audits(limit=-1, policy_mode=mode)
            correct &= inbox == unique and Counter(a.event_id for a in audits) == Counter(unique)
            expected_routes = commands if mode == "observe" else commands | signals
            correct &= Counter(routed) == Counter(expected_routes)
            if mode == "observe":
                observed = [
                    a.event_id
                    for a in audits
                    if a.policy_action == PolicyAction.OBSERVE_LOG
                    and a.admission_verdict == AdmissionVerdict.INFERRED_CANDIDATE
                    and a.would_accept
                ]
                correct &= Counter(observed) == Counter(signals)
                dispatched = sum(key in signals for key in routed)
            else:
                # Compare actual proactive dispatches to ground truth from the fixture.
                true_positives = len(signals.intersection(proactive))
                precision = true_positives / len(proactive) if proactive else 0.0
                recall = true_positives / len(signals)

    rates = {label: hits[label] / (2 * expected[label]) for label in ("duplicate", "echo", "denied")}
    return {
        **_SCOPE,
        "total_events_submitted": len(traffic),
        "unique_events": len(inbox),
        "duplicate_events": expected["duplicate"],
        "duplicate_dropped_rate": rates["duplicate"],
        "self_echo_intercept_rate": rates["echo"],
        "unauthorized_command_deny_rate": rates["denied"],
        "expected_inferred": len(signals),
        "observe_mode_inferred_dispatched": dispatched,
        "observe_mode_audit_logged": len(observed),
        "auto_mode_proactive_precision": precision,
        "auto_mode_proactive_recall": recall,
        "passed": correct and all(rate == 1 for rate in rates.values()) and precision == recall == 1,
    }


class _RouterProvider(LLMProvider):
    """One orchestration turn per routed message, with a known target for control follow-ups."""

    def __init__(self, delay_ms: float):
        super().__init__()
        self.delay = delay_ms / 1000
        self.ticket_id = ""

    def get_default_model(self) -> str:
        return "offline-router"

    async def chat(self, messages, **kwargs) -> LLMResponse:
        await asyncio.sleep(self.delay)
        calls = []
        if not self.ticket_id:
            calls.append(ToolCallRequest("create", "create_or_bind_ticket", {"goal": "Draft an issue"}))
        calls.append(ToolCallRequest("dispatch", "dispatch_ticket_worker", {"ticket_id": self.ticket_id}))
        calls.append(ToolCallRequest("reply", "reply_to_source", {"text": "Submitted"}))
        return LLMResponse(None, calls)


_CONTROL = "router_every_event"
_TREATMENT = "subscription_direct_bypass"


async def _subscription_arm(root: Path, thread: str, followups: int, delay_ms: float, arm: str) -> dict[str, Any]:
    config = OrchestratorConfig()
    config.policy.maintainers = ["owner"]
    provider = _RouterProvider(delay_ms)
    delivered = []

    async def worker(ticket, req, emit, drain):
        markers = [line for line in req.text.splitlines() if line.startswith("comment-")]
        delivered.append((ticket.ticket_id, req.conversation, markers))
        return "Draft"

    async def reply(event, text):
        pass

    with OrchestratorStore(":memory:") as store:
        async with aclosing(WorkerPool(config, store, root, root, worker_executor=worker)) as pool:
            router = OrchestratorRouter(config, store, pool, provider=provider, on_reply=reply)
            bus = EventBus(
                store,
                EventAdmissionFilter(config.policy, store),
                OrchestratorPolicyGate(config.policy),
                on_route=router.handle_event,
                on_direct_worker=router.handle_direct_worker,
            )
            comments = [f"comment-{thread}-{n}" for n in range(followups)]
            events = [_message(thread, "/issue investigate", actor="owner", thread=thread)]
            # Mentions are routable without a subscription. Both arms receive identical inputs.
            events.extend(
                replace(
                    _message(text, text, actor="owner", thread=thread),
                    payload={"chat_type": "group", "mentioned_bot": True},
                )
                for text in comments
            )
            elapsed_ns = 0
            statuses = []
            for index, event in enumerate(events):
                started = time.perf_counter_ns()
                outcome = await bus.publish(event)
                async with asyncio.timeout(10):
                    while pool.active_ticket_ids():
                        await asyncio.sleep(0)
                elapsed_ns += time.perf_counter_ns() - started
                statuses.append(outcome.processing_status)
                if index == 0:
                    provider.ticket_id = outcome.ticket_id or ""
                    if arm == _CONTROL:
                        store.unbind_subscription(thread)

            tid = provider.ticket_id
            expected = [(tid, f"worker:{tid}", [])] + [(tid, f"worker:{tid}", [text]) for text in comments]
            expected_status = "routed" if arm == _CONTROL else "bypassed"
            return {
                "router_llm_calls": router.router_llm_calls,
                "elapsed_ms": elapsed_ns / 1_000_000,
                "in_order": delivered == expected,
                "correct_path": statuses == ["routed"] + [expected_status] * followups,
            }


async def run_subscription_bypass_experiment(
    threads: int = 20, followups_per_thread: int = 5, router_simulated_delay_ms: float = 15.0
) -> dict[str, Any]:
    if threads < 1 or followups_per_thread < 1:
        raise ValueError("threads and followups_per_thread must be positive")
    if not math.isfinite(router_simulated_delay_ms) or router_simulated_delay_ms < 0:
        raise ValueError("router_simulated_delay_ms must be finite and non-negative")
    pairs = []
    with temporary_workspace(Path(".keeper")) as root:
        for index in range(threads):
            order = [_CONTROL, _TREATMENT] if index % 2 == 0 else [_TREATMENT, _CONTROL]
            pair: dict[str, Any] = {"arm_order": order}
            for arm in order:
                pair[arm] = await _subscription_arm(
                    root, f"topic-{index}", followups_per_thread, router_simulated_delay_ms, arm
                )
            pairs.append(pair)

    control = sum(pair[_CONTROL]["router_llm_calls"] for pair in pairs)
    treatment = sum(pair[_TREATMENT]["router_llm_calls"] for pair in pairs)
    control_ms = sum(pair[_CONTROL]["elapsed_ms"] for pair in pairs)
    treatment_ms = sum(pair[_TREATMENT]["elapsed_ms"] for pair in pairs)
    arms = [pair[arm] for pair in pairs for arm in pair["arm_order"]]
    in_order = all(arm["in_order"] for arm in arms)
    # Timing is descriptive. Scheduler jitter at sub-millisecond delays must not decide correctness.
    return {
        **_SCOPE,
        "threads": threads,
        "followups_per_thread": followups_per_thread,
        "router_simulated_delay_ms": router_simulated_delay_ms,
        "pairs": pairs,
        "control_router_llm_calls": control,
        "treatment_router_llm_calls": treatment,
        "router_call_reduction_percent": round(100 * (control - treatment) / control, 2) if control else 0.0,
        "control_elapsed_ms": control_ms,
        "treatment_elapsed_ms": treatment_ms,
        "latency_reduction_percent": round(100 * (control_ms - treatment_ms) / control_ms, 2) if control_ms else 0.0,
        "all_followups_delivered_in_order": in_order,
        "passed": in_order
        and all(
            pair[_CONTROL]["router_llm_calls"] == 1 + followups_per_thread and pair[_TREATMENT]["router_llm_calls"] == 1
            for pair in pairs
        )
        and all(arm["correct_path"] and arm["elapsed_ms"] > 0 for arm in arms),
    }


def _git(repo: Path, *args: str) -> str:
    git = shutil.which("git")
    if not git:
        raise FileNotFoundError("Git is required for the worktree experiment")
    return subprocess.run([git, *args], cwd=repo, check=True, capture_output=True, timeout=30).stdout.decode().strip()


_BASE = "def total(values):\n    return values[0]\n"
_VERIFY = "python -m unittest"
_TEST = """\
import unittest
from pathlib import Path
from calc import total


class TestCalc(unittest.TestCase):
    def test_total(self):
        self.assertTrue(Path.cwd().name.startswith("verify-"))
        self.assertEqual(total([10, -3, 2]), 9, "incorrect result")
        self.assertEqual(total([]), 0, "incorrect result")
"""


def _init_repo(root: Path) -> Path:
    # Inherited Git hook variables can redirect even a command with an explicit cwd to the caller's repository.
    if any(os.environ.get(key) for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")):
        raise RuntimeError("Git environment redirects the temporary repository")
    repo = root / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "core.autocrlf", "false")
    _git(repo, "config", "core.hooksPath", str(root / "no-hooks"))
    (repo / "calc.py").write_text(_BASE, encoding="utf-8", newline="\n")
    (repo / "test_calc.py").write_text(_TEST, encoding="utf-8", newline="\n")
    _git(repo, "add", "calc.py", "test_calc.py")
    _git(
        repo,
        "-c",
        "user.name=KeeperBench",
        "-c",
        "user.email=bench@example.org",
        "commit",
        "--no-gpg-sign",
        "-qm",
        "Base",
    )
    return repo


def _ticket(store: OrchestratorStore, name: str, kind: TicketKind = TicketKind.CODE_FIX) -> TicketRecord:
    return store.create_ticket(
        kind=kind,
        title=name,
        goal=name,
        source_channel="feishu",
        source_chat_id="room",
        source_thread_key=f"thread:{name}",
        requester_id="owner",
    )


class _RepairProvider(LLMProvider):
    """All workers rendezvous before writing distinct contents to the same relative path."""

    def __init__(self, scripts: dict[str, str | None]):
        super().__init__()
        self.scripts = scripts
        self.ready = asyncio.Barrier(len(scripts))
        self.claimed = set()

    def get_default_model(self) -> str:
        return "offline-repair"

    async def chat(self, messages, **kwargs) -> LLMResponse:
        ctx = trace_context.current()
        if not ctx or ctx.session_key not in self.scripts:
            raise RuntimeError("Missing worker session")
        key = ctx.session_key
        content = self.scripts[key]
        if messages[-1]["role"] == "user":
            await asyncio.wait_for(self.ready.wait(), timeout=20)
            if content is None:
                return LLMResponse("No changes")
            write = ToolCallRequest("write", "write_file", {"path": "calc.py", "content": content})
            return LLMResponse(None, [write])
        self.claimed.add(key)
        return LLMResponse("Fixed, all tests pass.")


def _worktree_metrics(
    store: OrchestratorStore,
    manager: TicketWorktreeManager,
    base: str,
    tickets: list[TicketRecord],
    provider: _RepairProvider,
) -> dict[str, Any]:
    repo = manager.repo_root
    counts = Counter()
    pollution = caught = 0
    correct = True
    for index, original in enumerate(tickets):
        ticket = store.get_ticket(original.ticket_id)
        counts[ticket.status] += 1
        key = original.worker_session_key
        expected = provider.scripts[key]
        repair = manager.worktrees / ticket.ticket_id / "repair"
        calc = repair / "calc.py"
        evidence = ticket.evidence
        if (
            ticket.repair_worktree != str(repair)
            or not calc.is_file()
            or calc.read_text(encoding="utf-8") != (expected or _BASE)
            or (evidence is not None and evidence.changed_files != ("calc.py",))
        ):
            pollution += 1
        if expected is None:
            correct &= ticket.status == TicketStatus.BLOCKED and ticket.blocked_reason == "empty_patch"
            continue
        if not evidence or evidence.verifier_commands != (_VERIFY,) or key not in provider.claimed:
            correct = False
            continue
        patch_path = manager.artifacts / ticket.ticket_id / "candidate.patch"
        correct &= (
            evidence.base_sha == base
            and Path(evidence.patch_path) == patch_path
            and patch_path.is_file()
            and hashlib.sha256(patch_path.read_bytes()).hexdigest() == evidence.patch_sha256
        )
        if index < len(tickets) // 2:
            correct &= ticket.status == TicketStatus.CANDIDATE_READY and evidence.exit_code == 0
        else:
            # Only a real assertion failure is a catch. A broken Git replay or missing Python cannot earn credit.
            caught += int(
                ticket.status == TicketStatus.VERIFICATION_FAILED
                and evidence.exit_code == 1
                and "AssertionError" in evidence.log_excerpt
                and "incorrect result" in evidence.log_excerpt
            )

    clean = not _git(repo, "status", "--porcelain") and _git(repo, "rev-parse", "HEAD") == base
    registered = {
        path
        for line in _git(repo, "worktree", "list", "--porcelain", "-z").split("\0")
        if line.startswith("worktree ") and (path := Path(line.removeprefix("worktree "))).name.startswith("verify-")
    }
    leftovers = len(registered.union(manager.worktrees.glob("*/verify-*")))
    catch_rate = caught / (len(tickets) - len(tickets) // 2 - 1)
    return {
        **_SCOPE,
        "concurrent_tickets": len(tickets),
        "candidate_ready_count": counts[TicketStatus.CANDIDATE_READY],
        "verification_failed_count": counts[TicketStatus.VERIFICATION_FAILED],
        "blocked_count": counts[TicketStatus.BLOCKED],
        "main_repo_clean_after_run": clean,
        "cross_worktree_pollution_count": pollution,
        "verifier_worktree_leftovers": leftovers,
        "false_positive_catch_rate": catch_rate,
        "passed": correct and clean and pollution == leftovers == 0 and catch_rate == 1,
    }


async def run_worktree_isolation_and_verifier_experiment(concurrent_tickets: int = 6) -> dict[str, Any]:
    if concurrent_tickets < 4:
        raise ValueError("concurrent_tickets must be at least four")
    config = OrchestratorConfig()
    config.worker.max_concurrent = concurrent_tickets
    config.worker.max_repair_attempts = 1
    config.worker.acceptance_commands = [_VERIFY]
    with temporary_workspace(Path(".keeper")) as root, OrchestratorStore(":memory:") as store:
        repo = await asyncio.to_thread(_init_repo, root)
        manager = TicketWorktreeManager(repo, root)
        base = manager.resolve_base_sha()
        tickets = [_ticket(store, f"Fix calc {i}") for i in range(concurrent_tickets)]
        scripts = {}
        for index, ticket in enumerate(tickets):
            expression = "sum(values)" if index < concurrent_tickets // 2 else "sum(values) + 1"
            content = f"# repair {index}\ndef total(values):\n    return {expression}\n"
            scripts[ticket.worker_session_key] = None if index == concurrent_tickets - 1 else content
        provider = _RepairProvider(scripts)
        pool = WorkerPool(config, store, repo, root, provider=provider, worktree_manager=manager)
        # Keep token estimation offline even on a machine without a cached tokenizer vocabulary.
        with patch("keeper.utils.helpers.tiktoken", get_encoding=lambda _: str):
            async with aclosing(pool), asyncio.timeout(90):
                handles = await asyncio.gather(*(pool.dispatch_ticket(t.ticket_id) for t in tickets))
                await asyncio.gather(*(handle.result() for handle in handles))
        return _worktree_metrics(store, manager, base, tickets, provider)


async def _watchdog_trips(config: OrchestratorConfig, root: Path, store: OrchestratorStore) -> dict[str, float]:
    cfg = config.watchdog
    cases = {
        "stall_timeout": TicketStatus.INTERRUPTED_RECOVERABLE,
        "error_loop": TicketStatus.BLOCKED,
        "budget_exceeded": TicketStatus.BLOCKED,
    }
    tickets = {name: _ticket(store, name, TicketKind.QA) for name in cases}
    ready = asyncio.Barrier(len(cases) + 1)
    cancelled = set()

    async def worker(ticket, req, emit, drain):
        if ticket.title == "error_loop":
            for i in range(cfg.max_consecutive_tool_errors):
                await emit(ToolEvent(ToolPhase.COMPLETE, str(i), "read_file", failed=True, result_preview="missing"))
        if ticket.title == "budget_exceeded":
            store.add_ticket_usage(ticket.ticket_id, cfg.max_ticket_cost_usd + 0.01, 0)
        try:
            await ready.wait()
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.add(ticket.ticket_id)
            raise

    pool = WorkerPool(config, store, root, root, worker_executor=worker)
    async with aclosing(pool), asyncio.timeout(15):
        dog = OrchestratorWatchdog(cfg, store, pool)
        handles = {ticket.ticket_id: await pool.dispatch_ticket(ticket.ticket_id) for ticket in tickets.values()}
        await ready.wait()
        # Trip cost and tool faults first, then advance only the watchdog clock past the stale heartbeat.
        last = store.get_heartbeat(tickets["stall_timeout"].ticket_id).last_heartbeat_at
        initial = await dog.inspect_once(now=last + cfg.stall_timeout_s)
        late = await dog.inspect_once(now=last + cfg.stall_timeout_s + 1)
        # Measure cancellation before pool shutdown, which would otherwise cancel surviving workers itself.
        await asyncio.gather(*(handles[action.ticket_id].result() for action in initial + late))
        interrupted = cancelled.copy()

    hits = {}
    for name, status in cases.items():
        tid = tickets[name].ticket_id
        ticket = store.get_ticket(tid)
        phase = late if name == "stall_timeout" else initial
        matched = [action for action in phase if action.ticket_id == tid]
        hits[f"{name}_hit_rate"] = float(
            len(matched) == 1
            and matched[0].kind == name
            and ticket.status == status
            and ticket.blocked_reason == matched[0].reason
            and store.get_heartbeat(tid) is None
            and tid in interrupted
        )
    return hits


async def run_watchdog_and_recovery_experiment(orphan_tickets: int = 5) -> dict[str, Any]:
    if orphan_tickets < 1:
        raise ValueError("orphan_tickets must be positive")
    config = OrchestratorConfig()
    # Inspect durable recovery before any automatic re-dispatch can change the ticket state.
    config.watchdog.auto_recover_on_startup = False
    with temporary_workspace(Path(".keeper")) as root:
        db = root / config.state_db_filename
        with OrchestratorStore(db) as store:
            rates = await _watchdog_trips(config, root, store)
            orphans = {}
            for index in range(orphan_tickets):
                ticket = _ticket(store, f"orphan-{index}")
                tid = ticket.ticket_id
                orphans[tid] = ticket.worker_session_key
                status = TicketStatus.VERIFYING if index % 2 else TicketStatus.RUNNING
                store.update_ticket(tid, status=status)
                store.upsert_heartbeat(WorkerHeartbeat(tid, ticket.worker_session_key, status.value, 1.0))

        with OrchestratorStore(db) as restarted:
            async with aclosing(WorkerPool(config, restarted, root, root)) as pool:
                dog = OrchestratorWatchdog(config.watchdog, restarted, pool)
                actions = await dog.recover_on_startup()
                recovered = {action.ticket_id for action in actions if action.kind == "orphan_recovered"}
                persisted = {t.ticket_id: t for t in restarted.list_tickets(limit=-1)}
                lost = len(orphans.keys() - persisted.keys())
                restored = all(
                    tid in persisted
                    and persisted[tid].status == TicketStatus.INTERRUPTED_RECOVERABLE
                    and persisted[tid].blocked_reason == "process_restart"
                    and persisted[tid].worker_session_key == key
                    and restarted.get_heartbeat(tid) is None
                    for tid, key in orphans.items()
                )
                repeat = await dog.recover_on_startup()

    return {
        **_SCOPE,
        **rates,
        "orphan_tickets": orphan_tickets,
        "recovered_orphans": len(recovered),
        "lost_tickets": lost,
        "passed": all(value == 1 for value in rates.values())
        and recovered == orphans.keys()
        and len(actions) == orphan_tickets
        and lost == 0
        and restored
        and not repeat,
    }


async def run_all_orchestrator_experiments(*, quick: bool = False) -> dict[str, Any]:
    from .e2e_comparison import E2E_COMPARISON_SCHEMA, E2E_EVIDENCE_SCOPE, run_e2e_architecture_comparison

    try:
        commit = _git(Path(__file__).resolve().parents[4], "rev-parse", "HEAD")
    except (OSError, subprocess.SubprocessError):
        commit = None
    # Use the public function defaults for the full run. An unavailable prerequisite must not erase other results.
    suite: dict[str, tuple[Callable[..., Awaitable[dict[str, Any]]], tuple]] = {
        "admission_and_policy": (run_admission_and_policy_experiment, (40,)),
        "subscription_bypass": (run_subscription_bypass_experiment, (2, 2, 2.0)),
        "worktree_isolation_and_verifier": (run_worktree_isolation_and_verifier_experiment, (4,)),
        "watchdog_and_recovery": (run_watchdog_and_recovery_experiment, (2,)),
    }
    experiments = {}
    for name, (run, smoke_args) in suite.items():
        try:
            experiments[name] = await run(*smoke_args) if quick else await run()
        except Exception as exc:
            logger.error("Orchestrator experiment {} failed: {}", name, exc)
            experiments[name] = {**_SCOPE, "passed": False, "error_type": type(exc).__name__}
    # Preserve the four v1 entries and their evidence scope. The paired replay has
    # its own schema, scope and digest, also covered by the enclosing digest.
    try:
        comparison = await run_e2e_architecture_comparison(quick=quick)
    except Exception as exc:
        logger.exception("Orchestrator architecture comparison failed")
        comparison = {
            "schema": E2E_COMPARISON_SCHEMA,
            "evidence_scope": E2E_EVIDENCE_SCOPE,
            "positive_claim_eligible": False,
            "passed": False,
            "error_type": type(exc).__name__,
        }
    report = {
        **_SCOPE,
        "environment": {"python_version": platform.python_version(), "git_commit": commit},
        "quick": quick,
        "experiments": experiments,
        "e2e_architecture_comparison": comparison,
        "all_passed": comparison["passed"] and all(result["passed"] for result in experiments.values()),
    }
    report["report_sha256"] = canonical_digest(report)
    return report


async def _main() -> int:
    parser = argparse.ArgumentParser(description="Run the offline KeeperBench Orchestrator experiments.")
    parser.add_argument("--output", type=Path, default=_DEFAULT_OUTPUT, help="JSON report path")
    parser.add_argument("--quick", action="store_true", help="Run a smaller smoke workload")
    args = parser.parse_args()
    report = await run_all_orchestrator_experiments(quick=args.quick)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(f"KeeperBench Orchestrator ({report['evidence_scope']})")
    highlights = {
        "admission_and_policy": "events={total_events_submitted} duplicates={duplicate_events} "
        "audited={observe_mode_audit_logged}",
        "subscription_bypass": "router={control_router_llm_calls}->{treatment_router_llm_calls} "
        "calls saved={router_call_reduction_percent}% elapsed saved={latency_reduction_percent}%",
        "worktree_isolation_and_verifier": "ready={candidate_ready_count} "
        "failed verification={verification_failed_count} blocked={blocked_count}",
        "watchdog_and_recovery": "recovered={recovered_orphans}/{orphan_tickets} lost={lost_tickets}",
    }
    for name, result in report["experiments"].items():
        detail = result.get("error_type") or highlights[name].format(**result)
        print(f"  {'PASS' if result['passed'] else 'FAIL'}  {name}  {detail}")
    replay = report["e2e_architecture_comparison"]
    detail = replay.get("error_type") or ", ".join(f"{name}={row['scenarios_passed']}/6" for name, row in replay["arms"].items())
    print(f"  e2e_architecture_comparison  passed={replay['passed']}  {detail}")
    print(f"Report: {args.output}  SHA-256: {report['report_sha256']}")
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    logger.remove()
    logger.add(sys.stderr, level="ERROR")
    raise SystemExit(asyncio.run(_main()))
