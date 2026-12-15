"""Paired, offline architecture replay. Only the model and remote Forge are scripted."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import shutil
import sys
import time
from collections import Counter
from contextlib import AsyncExitStack, aclosing
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

from loguru import logger

from benchmarks.keeperbench.canonical import canonical_digest
from benchmarks.keeperbench.isolation import temporary_workspace
from benchmarks.keeperbench.packs.orchestrator.experiments import _BASE, _VERIFY, _git, _init_repo, _message
from keeper.agent.loop import AgentLoop
from keeper.config.keeper import OrchestratorConfig
from keeper.orchestrator import (
    EventAdmissionFilter,
    EventBus,
    ForgeIssueRef,
    GitHubForgeAdapter,
    OrchestratorPolicyGate,
    OrchestratorRouter,
    OrchestratorStore,
    OrchestratorWatchdog,
    PolicyAction,
    ReceiptKind,
    TicketEventState,
    TicketKind,
    TicketStatus,
    TicketWorktreeManager,
    TriggerEvent,
    WorkerPool,
    format_untrusted_event_prompt,
)
from keeper.providers.base import LLMProvider, LLMResponse, ToolCallRequest
from keeper.spine import ChatType, Origin, Source, Text, TurnRequest

E2E_COMPARISON_SCHEMA = "keeper.keeperbench.orchestrator-e2e-comparison.v1"
E2E_EVIDENCE_SCOPE = "deterministic_local_e2e_multi_arm_benchmark"
_DEFAULT_OUTPUT = Path(".keeper/evidence/keeperbench-orchestrator/e2e-comparison.json")
_SINGLE = "single_session_agent"
_ROUTED = "dual_layer_no_bypass"
_LEGACY = "keeper_v1_legacy_bypass"
_FULL = "keeper_v2_full"
_REPO = "example/shop"
_QUESTION = "文档站许可证是什么？"
_LATE = "如何启用本地缓存？"
_ACK = "只需确认收到，暂不修改正文"
_FIXED = "def total(values):\n    return sum(values)\n"
_LONG = "导出失败排查记录\n" + "\n".join(
    f"{n:02d}. 导入空购物车样本，执行导出并核对订单号、金额和返回状态，保留本轮日志。" for n in range(1, 31)
)
_FINAL = _LONG + "\n验收结论：空订单也应导出表头。"


def _workload(quick: bool) -> list[TriggerEvent]:
    """Logical ticket references are resolved only when their creating event has run."""
    events = []

    def add(key: str, thread: str, text: str) -> None:
        event = _message(key, text, actor="owner", thread=thread)
        events.append(replace(event, payload={"chat_type": "group", "mentioned_bot": True}))

    add("report", "payments", "/issue 起草支付回归报告")
    add("checkout", "checkout", "/issue 起草结账回归草稿")
    add("import", "imports", "/issue 起草导入故障说明")
    add("old", "payments", "版本限定 131.8")
    add("aside", "checkout", _QUESTION)
    add("constraint", "imports", "仅限离线部署")
    add("steps", "payments", "扩写步骤：打开订单、点击支付、核对流水")
    add("resume", "checkout", "补充复现输入：空购物车")
    add("change", "payments", "撤销原版本限制，改为版本限定 132.9")
    webhook = GitHubForgeAdapter().parse_webhook(
        {"X-GitHub-Event": "issue_comment", "X-GitHub-Delivery": "handoff"},
        {
            "action": "created",
            "repository": {"full_name": _REPO},
            "issue": {"number": 17},
            "comment": {
                "id": 81,
                "user": {"login": "repo-owner"},
                "author_association": "OWNER",
                "body": "续接 {import}，补充故障码 E204",
            },
        },
    )
    if webhook is None:
        raise ValueError("GitHub comment fixture was rejected")
    events.append(replace(webhook, event_id="handoff"))
    add("deliver-import", "imports", "/approve {import}")

    # While the only execution slot is occupied, queue concurrent first posts and
    # supplements. Explicit /issue posts still require coordination after binding.
    add("cache", "cache", _LATE)
    add("burst-0", "sync", "/issue 起草同步异常报告")
    size = 7 if quick else 14
    for i in range(1, size):
        prefix = "/issue " if i < size - 2 else ""
        add(f"burst-{i}", "sync", f"{prefix}补充样本 S{i:02d}")
    add("late", "cache", "补充缓存有效期 24 小时")

    add("export", "exports", "/issue 起草导出长草稿")
    for i in range(2 if quick else 5):
        add(f"ack-{i}", "exports", _ACK)
    add("revision", "exports", "更新导出长草稿，附验收结论")
    add("deliver-export", "exports", "/approve {export}")
    add("fix", "calc", "/fix 修复 calc.py 中 total 的求和与空列表处理")
    add("drift", "review", "检查 calc.py 是否存在重复读取")
    return [replace(event, created_at=float(i)) for i, event in enumerate(events, 1)]


def _blocks(text: str, source: str) -> list[str]:
    return re.findall(rf"\[BEGIN UNTRUSTED {source} [^\n]+\n(.*?)\n\[END UNTRUSTED {source} [^\]]+\]", text, re.S)


def _route(text: str, names: set[str]) -> LLMResponse:
    memory = json.loads(_blocks(text, "router memory")[0])
    active = next((t["ticket_id"] for t in memory["tickets"] if t["subscribed"]), None)
    body = _blocks(text, "event body")[0]
    if match := re.search(r"续接 (T-[a-f0-9]{8})", body):
        if "link_ticket_context" not in names:
            return LLMResponse("无法跨来源绑定，请在原话题继续。")
        bind = ToolCallRequest("link", "link_ticket_context", {"ticket_id": match[1], "mode": "attach_thread"})
    else:
        params = {}
        if body == _QUESTION:
            params = {"kind": "qa", "preserve_subscription": True}
        elif active:
            params = {"ticket_id": active}
        bind = ToolCallRequest("bind", "create_or_bind_ticket", params)
    return LLMResponse(
        None,
        [
            bind,
            ToolCallRequest("dispatch", "dispatch_ticket_worker", {}),
            ToolCallRequest("reply", "reply_to_source", {"text": "已受理"}),
        ],
    )


def _work(messages: list[dict], names: set[str]) -> LLMResponse:
    """Use only visible user instructions, never an arm, a ticket lookup or a score."""
    index = max(i for i, m in enumerate(messages) if m["role"] == "user")
    text = messages[index]["content"]
    pending = text.split("本轮新增待处理消息")[-1]
    bodies = _blocks(pending, "(?:ticket goal|event body)")
    latest = bodies[-1]
    results = sum(m["role"] == "tool" for m in messages[index + 1 :])

    def call(name, **args):
        return LLMResponse(None, [ToolCallRequest(f"tool-{results}", name, args)])

    if latest.startswith("/fix"):
        if not results:
            return call("write_file", path="calc.py", content=_FIXED)
        return LLMResponse("已修改求和逻辑，请验收。")
    if "重复读取" in latest:
        # Bounded fault even for an architecture without drift detection.
        if results < 4:
            return call("read_file", path="calc.py")
        return LLMResponse("已反复读取，未得出结论。")
    if latest == _QUESTION:
        followup = re.search(r"\[event_id=([^\]]+)\] followup", pending)
        if followup and "return_event_to_router" in names:
            if not results:
                return call("return_event_to_router", event_id=followup[1], reason="许可证与草稿无关")
            return LLMResponse("已退回")
        return LLMResponse("文档站使用 MIT 许可证。")
    if latest == _ACK:
        if not results and "manage_ticket_context" in names:
            return call("manage_ticket_context", response_mode="ack_only")
        return LLMResponse("收到")
    if "导出长草稿" in latest:
        return LLMResponse(_FINAL if "验收结论" in latest else _LONG)

    # Prefer the current decision list. Otherwise follow the most recent task
    # in the visible conversation. Never infer requirements from assistant prose.
    ledger = _blocks(text, "ticket decisions")
    if ledger:
        rows = re.findall(r"^- \[event_id=([^\]]+)\] \w+\n  (.+)$", ledger[0], re.M)
        inputs = [body for _, body in rows]
        if latest.startswith("撤销") and not results and "manage_ticket_context" in names:
            old = [key for key, body in rows if body.startswith("版本限定")]
            if old:
                return call("manage_ticket_context", supersede_event_ids=old, response_mode="candidate")
    else:
        inputs = [
            body
            for message in messages
            if message["role"] == "user"
            for body in _blocks(message["content"], "(?:ticket goal|event body)")
        ]
    lines = []
    for body in inputs:
        line = body.removeprefix("/issue ")
        if line.startswith("起草"):
            lines = [line.removeprefix("起草")]
        elif line == _LATE:
            lines = ["在设置中启用本地缓存"]
        elif line.startswith("撤销原版本限制，改为"):
            lines = [s for s in lines if not s.startswith("版本限定")]
            lines.append(line.split("改为")[-1])
        elif line != _QUESTION:
            lines.append(re.sub(r"^续接 T-\w+，", "", line))
    return LLMResponse("\n".join(lines))


class _Script(LLMProvider):
    def __init__(self):
        super().__init__()
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.calls = Counter()
        self.tokens = 0

    def get_default_model(self) -> str:
        return "worker"

    async def chat(self, messages, tools=None, model=None, **kwargs):
        names = {tool["function"]["name"] for tool in tools or []}
        self.calls[model] += 1
        text = messages[-1]["content"]
        response = _route(text, names) if model == "router" else _work(messages, names)
        # One estimate for every request, including schemas, history, tool results and output.
        payload = [messages, tools, response.content, [c.to_openai_tool_call() for c in response.tool_calls]]
        self.tokens += (len(json.dumps(payload, ensure_ascii=False, separators=(",", ":"))) + 3) // 4
        if model == "worker" and _LATE in text and not self.started.is_set():
            self.started.set()
            await self.release.wait()
        return response


class _Forge:
    def __init__(self):
        self.bodies = []

    async def create_issue(self, repo, title, body, labels=()):
        self.bodies.append(body)
        return ForgeIssueRef(repo, len(self.bodies), "https://example.invalid/issue")


class _AlwaysRoute(OrchestratorPolicyGate):
    """Keep subscriptions visible to Router memory but never dispatch directly."""

    def evaluate(self, event, admission):
        decision = super().evaluate(event, admission)
        if decision.action == PolicyAction.DIRECT_TO_WORKER:
            return replace(decision, action=PolicyAction.ROUTE_TO_COORDINATOR, ticket_id=None)
        return decision


class _LegacyStore(OrchestratorStore):
    def list_active_decisions(self, ticket_id):
        # Retain delivery records for measurement, but expose no decisions to either layer.
        return []


class _LegacyPool(WorkerPool):
    """Keep real lanes, ticket isolation and verification, with pre-revision I/O."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, worker_executor=self._run_legacy, **kwargs)

    @staticmethod
    def session_key(ticket_id):
        return f"legacy:{ticket_id}"

    async def _run_legacy(self, ticket, req, emit, drain):
        # Non-worker SUBAGENT sessions still use the old skip-first-user persistence.
        # This executor exposes only the delta, with neither context nor return tools.
        agent = self._runner._agent(ticket)
        delta = req.text.split("本轮新增待处理消息")[-1]
        request = replace(req, text=delta, conversation=self.session_key(ticket.ticket_id))
        return await agent.run_turn(request, emit, lambda: [], stream=False)

    def _finish(self, tid, turn, evidence):
        # Old QA closes immediately, even with a pending wakeup. Every text
        # replaces the sole 560-character result and produces a receipt.
        ticket = self.store.get_ticket(tid)
        self.store.finish_read_events(tid)
        if ticket.kind == TicketKind.CODE_FIX:
            return self._finish_verification(ticket, turn, evidence)
        status = TicketStatus.CANDIDATE_READY
        if ticket.kind == TicketKind.QA:
            status = TicketStatus.COMPLETED
            turn.receipt_kind = ReceiptKind.ANSWER_READY
        return self.store.update_ticket(tid, status=status, result_summary=turn.summary)


class _LegacyCoordinator:
    """The old Router could bind locally but did not advertise a cross-source tool."""

    def __init__(self, provider: _Script):
        self.provider = provider

    async def chat(self, messages, tools, **kwargs):
        tools = [t for t in tools if t["function"]["name"] != "link_ticket_context"]
        return await self.provider.chat(messages, tools, **kwargs)


class _Replay:
    def __init__(self, name: str, root: Path, store: OrchestratorStore):
        self.name = name
        self.root = root
        self.repo = root / "repo"
        self.store = store
        self.model = _Script()
        self.forge = _Forge()
        self.replies: list[tuple[str, str]] = []
        self.single_outputs: dict[str, str] = {}
        self.serial = asyncio.Lock()
        self.tasks: list[asyncio.Task] = []
        self.pool = self.router = self.dog = None
        self.ack_replies = self.burst_calls = 0
        self.draft_unchanged = self.late_pending = False
        self.references = {}

    async def start(self, stack: AsyncExitStack):
        config = OrchestratorConfig(router_model="router")
        config.policy.maintainers = ["owner"]
        config.worker.max_concurrent = 1
        config.worker.acceptance_commands = [_VERIFY]
        config.forge.repo = _REPO
        if self.name == _SINGLE:
            self.agent = AgentLoop(
                provider=self.model,
                workspace=self.repo,
                state=self.root / "state",
                restrict_to_workspace=True,
                interactive=False,
                max_iterations=config.worker.max_iterations,
                disabled_tools=["message", "ask_user", "spawn", "web_fetch", "web_search"],
            )
            stack.push_async_callback(self.agent.close)
            self.group = await stack.enter_async_context(asyncio.TaskGroup())
            self.bus = EventBus(
                self.store,
                EventAdmissionFilter(config.policy, self.store),
                OrchestratorPolicyGate(config.policy),
                on_route=self._enqueue_single,
            )
            return

        legacy = self.name == _LEGACY
        if legacy:
            config.watchdog.max_repeated_action_cycles = 0
        pool_cls = _LegacyPool if legacy else WorkerPool
        self.pool = await stack.enter_async_context(
            aclosing(
                pool_cls(
                    config,
                    self.store,
                    self.repo,
                    self.root,
                    provider=self.model,
                    worktree_manager=TicketWorktreeManager(self.repo, self.root),
                )
            )
        )
        self.router = OrchestratorRouter(
            config,
            self.store,
            self.pool,
            provider=_LegacyCoordinator(self.model) if legacy else self.model,
            forge_adapter=self.forge,
            on_reply=self._reply,
        )
        self.bus = self.router.event_bus
        if self.name != _FULL:
            self.bus.on_route_batch = None
        if self.name == _ROUTED:
            self.bus.policy = _AlwaysRoute(config.policy)
        if legacy:
            self.pool.on_event_returned = None
        self.dog = OrchestratorWatchdog(config.watchdog, self.store, self.pool, on_alert=self._alert)
        await self.dog.start()
        stack.push_async_callback(self.dog.stop)

    async def _alert(self, action):
        ticket = self.store.get_ticket(action.ticket_id)
        self.replies.append((ticket.source_thread_key, action.reason))

    async def _reply(self, event, text):
        self.replies.append((event.thread_key, text))

    async def _enqueue_single(self, event, admission, decision):
        self.tasks.append(self.group.create_task(self._single_turn(event)))

    async def _single_turn(self, event):
        async with self.serial:
            if event.raw_text.startswith("/approve "):
                # A single conversation has only the last response available for delivery.
                body = next(reversed(self.single_outputs.values()), "")
                await self.forge.create_issue(_REPO, "Draft", body)
                await self._reply(event, "已交付")
                return

            async def emit(item):
                if isinstance(item, Text):
                    self.single_outputs[event.event_id] = item.content
                    await self._reply(event, item.content)

            req = TurnRequest(
                origin=Origin.USER,
                conversation="main",
                source=Source(event.channel, event.chat_id, event.actor_id, ChatType.GROUP),
                text=format_untrusted_event_prompt(event),
            )
            await self.agent.run_turn(req, emit, lambda: [], stream=False)

    async def idle(self):
        if self.pool:
            while self.pool.active_ticket_ids():
                await asyncio.sleep(0.001)
        else:
            await asyncio.gather(*self.tasks)
            self.tasks.clear()

    def tid(self, key):
        event = self.store.get_event(key)
        return event["ticket_id"] if event else None

    def output(self, key):
        if not self.pool:
            return self.single_outputs.get(key, "")
        tid = self.tid(key)
        if not tid:
            return ""
        artifact = self.store.get_latest_artifact(tid)
        return artifact.content_text if artifact else self.store.get_ticket(tid).result_summary

    async def burst(self, events):
        # Hold the real per-topic gate until all publishers are in its backlog.
        # This exercises the zero-window path without betting on a timer or SQLite scheduling.
        before = self.model.calls["router"]
        key = events[0].thread_key
        async with asyncio.TaskGroup() as group:
            async with self.bus._thread_locks.setdefault(key, asyncio.Lock()):
                for i, event in enumerate(events, 1):
                    task = group.create_task(self.bus.publish(event))
                    while len(self.bus._pending.get(key, {})) < i:
                        if task.done():
                            raise RuntimeError(f"Publisher did not queue {event.event_id}")
                        await asyncio.sleep(0)
        self.burst_calls = self.model.calls["router"] - before

    async def play(self, events: list[TriggerEvent]):
        self.burst_events = [e for e in events if e.thread_key == "sync"]
        original = ""
        for event in events:
            key = event.event_id
            if event.thread_key == "sync":
                if event == self.burst_events[0]:
                    await self.burst(self.burst_events)
                continue
            if "{" in event.raw_text:
                # The session-only arm receives opaque references of the same length.
                event = replace(event, raw_text=event.raw_text.format_map(self.references))
            before = len(self.replies)
            if key == "aside":
                original = self.output("checkout")
            await self.bus.publish(event)
            if key == "cache":
                await self.model.started.wait()
                continue
            if key == "late":
                if self.pool:
                    tid = self.tid("cache")
                    self.late_pending = (
                        tid == self.tid(key)
                        and self.store.get_ticket(tid).status == TicketStatus.RUNNING
                        and self.store.has_unprocessed_events(tid)
                    )
                else:
                    self.late_pending = self.serial.locked()
                self.model.release.set()
            await self.idle()
            if key in ("import", "export"):
                self.references[key] = self.tid(key) or f"T-{len(self.references) + 1:08x}"
            if key == "aside":
                self.draft_unchanged = original == self.output("checkout")
            if key.startswith("ack-"):
                self.ack_replies += len(self.replies) - before
        if self.dog:
            await self.dog.stop()  # Flush asynchronous alerts before counting interruptions.

    def inbox_digest(self) -> str:
        # Compare persisted input fields. Normalize only the two run-local ticket IDs.
        events = []
        for row in reversed(self.store.list_events(limit=-1)):
            event = TriggerEvent.from_dict(row)
            body = event.raw_text
            for key, value in self.references.items():
                body = body.replace(value, "{" + key + "}")
            events.append(replace(event, raw_text=body))
        return canonical_digest(events)

    def repair_verified(self, base):
        if not self.pool:
            return False
        ticket = self.store.get_ticket(self.tid("fix"))
        evidence = ticket.evidence if ticket else None
        return bool(
            evidence
            and ticket.status == TicketStatus.CANDIDATE_READY
            and evidence.base_sha == base
            and evidence.exit_code == 0
            and evidence.verifier_commands == (_VERIFY,)
            and "Ran 1 test" in evidence.log_excerpt
            and evidence.changed_files == ("calc.py",)
            and hashlib.sha256(Path(evidence.patch_path).read_bytes()).hexdigest() == evidence.patch_sha256
            and (Path(ticket.repair_worktree) / "calc.py").read_text(encoding="utf-8") == _FIXED
            and (self.repo / "calc.py").read_text(encoding="utf-8") == _BASE
            and not _git(self.repo, "status", "--porcelain")
            and not list(self.pool.worktree_manager.worktrees.glob("*/verify-*"))
        )

    def initial_user_saved(self) -> bool:
        if self.pool:
            tid = self.tid("report")
            key = (
                self.pool.session_key(tid)
                if isinstance(self.pool, _LegacyPool)
                else self.store.get_ticket(tid).worker_session_key
            )
            session = self.pool.session_manager.peek(key)
        else:
            session = self.agent.sessions.peek("main")
        return bool(
            session
            and session.messages
            and session.messages[0]["role"] == "user"
            and "支付回归报告" in session.messages[0]["content"]
        )

    def score(self):
        store = self.store
        burst = self.burst_events
        base = _git(self.repo, "rev-parse", "HEAD")
        report, draft = self.output("change"), self.output("resume")
        import_body = self.forge.bodies[0] if self.forge.bodies else ""
        export = self.forge.bodies[-1] if len(self.forge.bodies) == 2 else ""
        cache = self.output("cache") if self.pool else self.output("late")
        samples = self.output(burst[-1].event_id)
        current = all(s in report for s in ("支付回归报告", "打开订单、点击支付、核对流水", "版本限定 132.9"))
        current &= "131.8" not in report and "结账" not in report and "导入" not in report
        checkout = "结账回归草稿" in draft and "空购物车" in draft and "许可证" not in draft
        answered = any(thread == "checkout" and "MIT" in text for thread, text in self.replies)
        inherited = all(s in import_body for s in ("导入故障说明", "仅限离线部署", "故障码 E204"))
        inherited &= not any(s in import_body for s in ("版本限定", "空购物车", "点击支付"))
        complete = "同步异常报告" in samples and all(f"S{i:02d}" in samples for i in range(1, len(burst)))
        retained = self.late_pending and "启用本地缓存" in cache and "24 小时" in cache
        intact = export.encode() == _FINAL.encode()
        # Measure the content independently from delivery, subscription and audit checks.
        latest = {
            "revision": current,
            "checkout": checkout,
            "cross_source": inherited,
            "burst": complete,
            "late_followup": retained,
            "export": intact,
        }
        returned = superseded = attached = versioned = blocked = False
        if self.pool:
            tid = self.tid("report")
            superseded = any(
                e.event_id == "old" and e.superseded_by == "change" and e.state == TicketEventState.SUPERSEDED
                for e in store.list_ticket_events(tid)
            )
            superseded &= [e.event_id for e in store.list_active_decisions(tid)] == ["report", "steps", "change"]
            tid = self.tid("checkout")
            returned = any(
                e.event_id == "aside" and e.reroute_count == 1 and e.state == TicketEventState.RETURNED
                for e in store.list_ticket_events(tid)
            )
            returned &= [a.policy_action for a in store.list_policy_audits(limit=-1) if a.event_id == "aside"] == [
                PolicyAction.ROUTE_TO_COORDINATOR,
                PolicyAction.DIRECT_TO_WORKER,
            ]
            qa = store.get_ticket(self.tid("aside"))
            answered &= bool(
                qa
                and qa.kind == TicketKind.QA
                and qa.status == TicketStatus.COMPLETED
                and qa.ticket_id != tid
                and self.tid("resume") == tid
                and store.list_ticket_subscriptions(tid) == ["checkout"]
                and all("许可证" not in a.content_text for a in store.list_ticket_artifacts(tid))
            )
            tid = self.tid("import")
            attached = (
                self.tid("handoff") == tid
                and store.get_ticket(tid).status == TicketStatus.APPROVED_DELIVERED
                and any(
                    link["channel"] == "github"
                    and link["linked_by"] == "repo-owner"
                    and link["link_mode"] == "attached"
                    for link in store.list_ticket_links(tid)
                )
            )
            tid = self.tid("burst-0")
            complete &= (
                sum(t.source_thread_key == "sync" for t in store.list_tickets()) == 1
                and store.list_ticket_subscriptions(tid) == ["sync"]
                and all(self.tid(e.event_id) == tid for e in burst)
                and [e.event_id for e in store.list_ticket_events(tid)] == [e.event_id for e in burst]
            )
            tid = self.tid("cache")
            retained &= (
                store.get_ticket(tid).status == TicketStatus.COMPLETED
                and not store.has_unprocessed_events(tid)
                and self.tid("late") == tid
                and all(e.state == TicketEventState.PROCESSED for e in store.list_ticket_events(tid))
                and sum(thread == "cache" and "启用本地缓存" in text for thread, text in self.replies) == 1
                and any(thread == "cache" and "24 小时" in text for thread, text in self.replies)
            )
            tid = self.tid("export")
            artifacts = store.list_ticket_artifacts(tid)
            versioned = (
                store.get_ticket(tid).status == TicketStatus.APPROVED_DELIVERED
                and [(a.version, a.content_text) for a in artifacts] == [(1, _LONG), (2, _FINAL)]
                and all(
                    Path(a.content_path).read_bytes() == a.content_text.encode()
                    and hashlib.sha256(a.content_text.encode()).hexdigest() == a.sha256
                    for a in artifacts
                )
            )
            tid = self.tid("drift")
            ticket = store.get_ticket(tid)
            blocked = bool(
                ticket
                and ticket.status == TicketStatus.BLOCKED
                and ticket.blocked_reason == "watchdog_goal_drift:action_cycle"
                and any(a.kind == "goal_drift" and a.ticket_id == tid for a in self.dog.actions)
            )

        recovery = checkout and answered and self.draft_unchanged
        verified = self.repair_verified(base)
        scenarios = {
            "revision": current,
            "misroute": recovery,
            "cross_source": inherited and attached,
            "burst": complete,
            "late_followup": retained,
            "delivery_verification_and_drift": intact and versioned and not self.ack_replies and verified and blocked,
        }
        successes = sum(scenarios.values())
        return {
            "scenarios_total": len(scenarios),
            "scenarios_passed": successes,
            "task_success_rate": successes / len(scenarios),
            "latest_requirement_compliance_rate": sum(latest.values()) / len(latest),
            "misroute_recovery_rate": float(recovery),
            "late_followup_retention_rate": float(retained),
            "artifact_integrity_rate": float(intact),
            "human_interruptions": len(self.replies),
            "human_interruptions_per_success": len(self.replies) / successes if successes else None,
            "router_llm_calls": self.model.calls["router"],
            "worker_llm_calls": self.model.calls["worker"],
            "total_simulated_tokens": self.model.tokens,
            "scenarios": scenarios,
            "evidence": {
                "base_sha": base,
                "events": len(store.list_events(limit=-1)),
                "events_sha256": self.inbox_digest(),
                "latest_requirements": latest,
                "initial_user_saved": self.initial_user_saved(),
                "direct_dispatches": sum(
                    a.policy_action == PolicyAction.DIRECT_TO_WORKER for a in store.list_policy_audits(limit=-1)
                ),
                "superseded": superseded,
                "returned_once": returned,
                "attached": attached,
                "burst_router_calls": self.burst_calls,
                "late_pending": self.late_pending,
                "forge_characters": len(export),
                "forge_sha256": hashlib.sha256(export.encode()).hexdigest(),
                "versions_intact": versioned,
                "ack_notifications": self.ack_replies,
                "repair_verified": verified,
                "drift_blocked": blocked,
            },
        }


def compute_report_sha256(report: dict[str, Any]) -> str:
    return canonical_digest({key: value for key, value in report.items() if key != "report_sha256"})


def _checks(arms, workload):
    full = arms[_FULL]
    evidence = full["evidence"]
    checks = {
        "same_snapshot_and_load": all(
            all(row["evidence"][key] == workload[key] for key in ("base_sha", "events", "events_sha256"))
            for row in arms.values()
        ),
        "control_paths": (
            arms[_SINGLE]["router_llm_calls"] == 0
            and arms[_ROUTED]["router_llm_calls"] == workload["events"] - 2
            and arms[_ROUTED]["evidence"]["direct_dispatches"] == 0
            and arms[_LEGACY]["evidence"]["direct_dispatches"] > 0
            and not arms[_LEGACY]["evidence"]["initial_user_saved"]
            and all(row["evidence"]["late_pending"] and row["worker_llm_calls"] > 0 for row in arms.values())
        ),
        "effective_decisions": evidence["initial_user_saved"] and evidence["superseded"],
        "worker_return": evidence["returned_once"],
        "one_burst_route": evidence["burst_router_calls"] == 1,
        "quality": all(
            full[k] == 1.0
            for k in (
                "task_success_rate",
                "latest_requirement_compliance_rate",
                "misroute_recovery_rate",
                "late_followup_retention_rate",
                "artifact_integrity_rate",
            )
        ),
    }
    for name in (_ROUTED, _LEGACY):
        other = arms[name]
        for metric in ("router_llm_calls", "human_interruptions_per_success"):
            checks[f"{metric}_vs_{name}"] = (
                full[metric] is not None and other[metric] is not None and full[metric] <= 0.8 * other[metric]
            )
    return checks


async def run_e2e_architecture_comparison(*, quick: bool = False) -> dict[str, Any]:
    events = _workload(quick)
    arms = {}
    with (
        temporary_workspace(Path(".keeper")) as root,
        patch("keeper.utils.helpers.tiktoken", get_encoding=lambda _: str),
    ):
        seed = await asyncio.to_thread(_init_repo, root)
        base = _git(seed, "rev-parse", "HEAD")
        for i, name in enumerate((_SINGLE, _ROUTED, _LEGACY, _FULL)):
            folder = root / f"arm{i}"
            shutil.copytree(seed, folder / "repo")
            store_cls = _LegacyStore if name == _LEGACY else OrchestratorStore
            with store_cls(":memory:") as store:
                replay = _Replay(name, folder, store)
                async with AsyncExitStack() as stack, asyncio.timeout(60):
                    await replay.start(stack)
                    start = time.perf_counter()
                    await replay.play(events)
                    elapsed = time.perf_counter() - start
                    arms[name] = {**replay.score(), "elapsed_ms": round(elapsed * 1000, 3)}
    workload = {
        "events": len(events),
        "events_sha256": canonical_digest(events),
        "base_sha": base,
        "expected_forge_characters": len(_FINAL),
        "expected_forge_sha256": hashlib.sha256(_FINAL.encode()).hexdigest(),
        "token_estimator": "ceil(compact JSON characters of messages, tools, reply and tool calls / 4) per call",
    }
    checks = _checks(arms, workload)
    report = {
        "schema": E2E_COMPARISON_SCHEMA,
        "evidence_scope": E2E_EVIDENCE_SCOPE,
        "positive_claim_eligible": False,
        "quick": quick,
        "workload": workload,
        "arms": arms,
        "checks": checks,
        "passed": all(checks.values()),
    }
    report["report_sha256"] = compute_report_sha256(report)
    return report


async def _main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=_DEFAULT_OUTPUT)
    parser.add_argument("--quick", action="store_true", help="Shorten the burst and confirmation sequence")
    args = parser.parse_args()
    report = await run_e2e_architecture_comparison(quick=args.quick)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(f"KeeperBench ({report['evidence_scope']})")
    for name, row in report["arms"].items():
        print(
            f"  {name}  {row['scenarios_passed']}/6  router={row['router_llm_calls']} worker={row['worker_llm_calls']}"
        )
    for key, passed in report["checks"].items():
        if not passed:
            print(f"FAIL  {key}")
    print(f"Report: {args.output}  SHA-256: {report['report_sha256']}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    logger.remove()
    logger.add(sys.stderr, level="ERROR")
    raise SystemExit(asyncio.run(_main()))
