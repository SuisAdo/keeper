"""Orchestrator 的事件、策略决策与工单模型。时间戳均为 Unix 秒。"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field, fields
from enum import StrEnum
from typing import Any


class EventSourceKind(StrEnum):
    IM = "im"
    FORGE_WEBHOOK = "forge_webhook"
    CRON = "cron"
    CLI = "cli"


class EventKind(StrEnum):
    IM_MESSAGE = "im.message"
    SLASH_COMMAND = "command.slash"
    ISSUE_OPENED = "issue.opened"
    ISSUE_COMMENTED = "issue.commented"
    PR_COMMENTED = "pr.commented"
    CI_FAILED = "ci.failed"
    CRON_TICK = "cron.tick"


class ActorRole(StrEnum):
    MAINTAINER = "maintainer"
    CONTRIBUTOR = "contributor"
    MEMBER = "member"
    SYSTEM = "system"


class AdmissionVerdict(StrEnum):
    EXPLICIT_COMMAND = "explicit_command"
    SUBSCRIBED_THREAD = "subscribed_thread"
    INFERRED_CANDIDATE = "inferred_candidate"
    IGNORED = "ignored"


class PolicyAction(StrEnum):
    DROP = "drop"
    OBSERVE_LOG = "observe_log"
    DENY = "deny"
    ROUTE_TO_COORDINATOR = "route_to_coordinator"
    DIRECT_TO_WORKER = "direct_to_worker"


class TicketKind(StrEnum):
    QA = "qa"
    ISSUE_DRAFT = "issue_draft"
    CODE_FIX = "code_fix"


class TicketEventState(StrEnum):
    DELIVERED = "delivered"
    READ = "read"
    PROCESSED = "processed"
    RETURNED = "returned"
    SUPERSEDED = "superseded"


class TicketEventRole(StrEnum):
    INITIAL = "initial"
    FOLLOWUP = "followup"
    GUIDANCE = "guidance"
    VERIFIER_FEEDBACK = "verifier_feedback"


class ReceiptKind(StrEnum):
    CANDIDATE_PRODUCED = "candidate_produced"
    ANSWER_READY = "answer_ready"
    ACKNOWLEDGED = "acknowledged"
    CLARIFICATION_NEEDED = "clarification_needed"
    EVENT_RETURNED = "event_returned"
    FAILED = "failed"


class TicketStatus(StrEnum):
    OPEN = "open"
    DISPATCHED = "dispatched"
    RUNNING = "running"
    VERIFYING = "verifying"
    CANDIDATE_READY = "candidate_ready"
    VERIFICATION_FAILED = "verification_failed"
    BLOCKED = "blocked"
    APPROVED_DELIVERED = "approved_delivered"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    INTERRUPTED_RECOVERABLE = "interrupted_recoverable"


ACTIVE_TICKET_STATUSES = frozenset(
    {
        TicketStatus.OPEN,
        TicketStatus.DISPATCHED,
        TicketStatus.RUNNING,
        TicketStatus.VERIFYING,
        TicketStatus.INTERRUPTED_RECOVERABLE,
    }
)
TERMINAL_TICKET_STATUSES = frozenset({TicketStatus.APPROVED_DELIVERED, TicketStatus.COMPLETED, TicketStatus.CANCELLED})


@dataclass(frozen=True)
class TriggerEvent:
    event_id: str
    idempotency_key: str
    source_kind: EventSourceKind
    event_kind: EventKind
    channel: str
    chat_id: str
    thread_key: str
    actor_id: str
    actor_role: ActorRole = ActorRole.MEMBER
    title: str = ""
    raw_text: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    message_id: str | None = None
    reply_to_chat_id: str | None = None
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["source_kind"] = self.source_kind.value
        data["event_kind"] = self.event_kind.value
        data["actor_role"] = self.actor_role.value
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TriggerEvent:
        # 收件箱还包含处理状态等列，重建原始事件时仅取输入字段。
        values = {f.name: data[f.name] for f in fields(cls) if f.name in data}
        values["source_kind"] = EventSourceKind(data["source_kind"])
        values["event_kind"] = EventKind(data["event_kind"])
        values["actor_role"] = ActorRole(data.get("actor_role", ActorRole.MEMBER))
        return cls(**values)


@dataclass(frozen=True)
class AdmissionResult:
    verdict: AdmissionVerdict
    reason: str
    command: str | None = None
    command_args: str = ""
    subscribed_ticket_id: str | None = None
    matched_signals: tuple[str, ...] = ()
    signal_score: int = 0


@dataclass(frozen=True)
class PolicyDecision:
    action: PolicyAction
    reason: str
    actor_role: ActorRole
    would_accept: bool = False
    ticket_id: str | None = None
    reply_message: str | None = None


@dataclass(frozen=True)
class CandidateEvidence:
    base_sha: str
    head_sha: str | None = None
    patch_path: str = ""
    patch_sha256: str = ""
    changed_files: tuple[str, ...] = ()
    verifier_commands: tuple[str, ...] = ()
    exit_code: int = -1
    log_excerpt: str = ""
    verified_at: float = field(default_factory=time.time)
    cost_usd: float = 0.0
    total_tokens: int = 0

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["changed_files"] = list(self.changed_files)
        data["verifier_commands"] = list(self.verifier_commands)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CandidateEvidence:
        values = dict(data)
        values["changed_files"] = tuple(data.get("changed_files", ()))
        values["verifier_commands"] = tuple(data.get("verifier_commands", ()))
        return cls(**values)


@dataclass(frozen=True)
class TicketEventRecord:
    ticket_id: str
    event_id: str
    seq: int
    role: TicketEventRole
    state: TicketEventState
    actor_id: str
    thread_key: str
    content: str
    superseded_by: str | None = None
    reroute_count: int = 0
    return_reason: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


@dataclass(frozen=True)
class TicketArtifact:
    ticket_id: str
    version: int
    kind: str
    content_text: str
    content_path: str = ""
    sha256: str = ""
    summary: str = ""
    is_new_version: bool = True
    created_at: float = field(default_factory=time.time)


@dataclass(frozen=True)
class WorkerCompletionReceipt:
    ticket_id: str
    status: TicketStatus
    summary: str
    changed_files: tuple[str, ...] = ()
    exit_code: int | None = None
    patch_path: str = ""
    cost_usd: float = 0.0
    total_tokens: int = 0
    duration_ms: float = 0.0
    error: str | None = None
    receipt_kind: ReceiptKind = ReceiptKind.CANDIDATE_PRODUCED
    artifact_version: int | None = None
    artifact_sha256: str = ""
    question: str = ""

    def to_compact_text(self) -> str:
        """为 Router 保留状态、用量和简短结果，完整内容由工单持久化。"""
        lines = [
            f"{self.ticket_id} {self.status.value} exit={self.exit_code} files={len(self.changed_files)} "
            f"cost_usd={self.cost_usd:.4f} tokens={self.total_tokens} duration_ms={self.duration_ms:.0f}",
            self.summary[:560],
        ]
        if self.error:
            lines.append(f"error={self.error[:240]}")
        if self.patch_path:
            lines.append(f"patch={self.patch_path[:160]}")
        if self.changed_files:
            lines.append(", ".join(path[:80] for path in self.changed_files[:4]))
        return "\n".join(lines)[:1199]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        data["receipt_kind"] = self.receipt_kind.value
        data["changed_files"] = list(self.changed_files)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WorkerCompletionReceipt:
        values = dict(data)
        values["status"] = TicketStatus(data["status"])
        values["receipt_kind"] = ReceiptKind(data.get("receipt_kind", ReceiptKind.CANDIDATE_PRODUCED))
        values["changed_files"] = tuple(data.get("changed_files", ()))
        return cls(**values)


@dataclass
class TicketRecord:
    ticket_id: str
    kind: TicketKind
    status: TicketStatus
    title: str
    goal: str
    source_channel: str
    source_chat_id: str
    source_thread_key: str
    requester_id: str
    repo: str = ""
    base_sha: str = ""
    acceptance_commands: tuple[str, ...] = ()
    worker_session_key: str = ""
    repair_worktree: str = ""
    attempt_count: int = 0
    cost_usd: float = 0.0
    total_tokens: int = 0
    result_summary: str = ""
    blocked_reason: str = ""
    evidence: CandidateEvidence | None = None
    external_ref: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


@dataclass(frozen=True)
class WorkerHeartbeat:
    ticket_id: str
    worker_session_key: str
    phase: str
    last_heartbeat_at: float
    last_tool_name: str = ""
    consecutive_tool_errors: int = 0
    last_error_signature: str = ""
    iteration: int = 0
    cost_usd: float = 0.0
    total_tokens: int = 0
    recent_actions: tuple[str, ...] = ()
    touched_files: tuple[str, ...] = ()
    stagnant_verifications: int = 0


@dataclass(frozen=True)
class PolicyAuditRecord:
    audit_id: str
    event_id: str
    thread_key: str
    actor_id: str
    actor_role: ActorRole
    admission_verdict: AdmissionVerdict
    policy_mode: str
    policy_action: PolicyAction
    would_accept: bool
    reason: str
    ticket_id: str | None
    created_at: float
