"""Orchestrator 的 SQLite 状态库。同步接口供 CLI 使用，异步接口将完整操作交给工作线程。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import threading
import time
import uuid
from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, replace
from functools import wraps
from pathlib import Path
from typing import Any

from .models import (
    ACTIVE_TICKET_STATUSES,
    TERMINAL_TICKET_STATUSES,
    ActorRole,
    AdmissionVerdict,
    CandidateEvidence,
    PolicyAction,
    PolicyAuditRecord,
    TicketArtifact,
    TicketEventRecord,
    TicketEventRole,
    TicketEventState,
    TicketKind,
    TicketRecord,
    TicketStatus,
    TriggerEvent,
    WorkerHeartbeat,
)

_PROCESSING_STATUSES = ("received", "routed", "bypassed", "observed", "dropped", "denied", "failed")
_INBOX_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS event_inbox (
    event_id TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    source_kind TEXT NOT NULL,
    event_kind TEXT NOT NULL,
    channel TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    thread_key TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    title TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    message_id TEXT,
    reply_to_chat_id TEXT,
    admission_verdict TEXT,
    policy_action TEXT,
    processing_status TEXT NOT NULL DEFAULT 'received'
        CHECK (processing_status IN ({", ".join(f"'{status}'" for status in _PROCESSING_STATUSES)})),
    ticket_id TEXT,
    error TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""
_SCHEMA = """
PRAGMA busy_timeout=5000;
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    title TEXT NOT NULL,
    goal TEXT NOT NULL,
    source_channel TEXT NOT NULL,
    source_chat_id TEXT NOT NULL,
    source_thread_key TEXT NOT NULL,
    requester_id TEXT NOT NULL,
    repo TEXT NOT NULL DEFAULT '',
    base_sha TEXT NOT NULL DEFAULT '',
    acceptance_commands_json TEXT NOT NULL DEFAULT '[]',
    worker_session_key TEXT NOT NULL,
    repair_worktree TEXT NOT NULL DEFAULT '',
    attempt_count INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0.0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    result_summary TEXT NOT NULL DEFAULT '',
    blocked_reason TEXT NOT NULL DEFAULT '',
    evidence_json TEXT,
    external_ref_json TEXT NOT NULL DEFAULT '{}',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS tickets_created ON tickets(created_at);
CREATE INDEX IF NOT EXISTS tickets_status_created ON tickets(status, created_at);

CREATE TABLE IF NOT EXISTS ticket_events (
    ticket_id TEXT NOT NULL REFERENCES tickets(ticket_id) ON DELETE CASCADE,
    event_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL,
    state TEXT NOT NULL,
    actor_id TEXT NOT NULL DEFAULT '',
    thread_key TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    superseded_by TEXT,
    reroute_count INTEGER NOT NULL DEFAULT 0,
    return_reason TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (ticket_id, event_id)
);
CREATE INDEX IF NOT EXISTS ticket_events_seq ON ticket_events(ticket_id, seq);
CREATE INDEX IF NOT EXISTS ticket_events_state_seq ON ticket_events(ticket_id, state, seq);
CREATE INDEX IF NOT EXISTS ticket_events_event ON ticket_events(event_id, reroute_count);

CREATE TABLE IF NOT EXISTS ticket_artifacts (
    ticket_id TEXT NOT NULL REFERENCES tickets(ticket_id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    kind TEXT NOT NULL,
    content_text TEXT NOT NULL,
    content_path TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    PRIMARY KEY (ticket_id, version)
);
CREATE INDEX IF NOT EXISTS ticket_artifacts_sha256 ON ticket_artifacts(ticket_id, sha256);

CREATE TABLE IF NOT EXISTS ticket_subscriptions (
    thread_key TEXT PRIMARY KEY,
    ticket_id TEXT NOT NULL REFERENCES tickets(ticket_id) ON DELETE CASCADE,
    active INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS subscriptions_ticket_active ON ticket_subscriptions(ticket_id, active);

CREATE TABLE IF NOT EXISTS ticket_links (
    ticket_id TEXT NOT NULL REFERENCES tickets(ticket_id) ON DELETE CASCADE,
    thread_key TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT '',
    chat_id TEXT NOT NULL DEFAULT '',
    link_mode TEXT NOT NULL CHECK (link_mode IN ('owner', 'attached', 'reference_only')),
    linked_by TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    PRIMARY KEY (ticket_id, thread_key)
);
CREATE INDEX IF NOT EXISTS ticket_links_thread_mode ON ticket_links(thread_key, link_mode);
INSERT OR IGNORE INTO ticket_links (ticket_id, thread_key, channel, chat_id, link_mode, linked_by, created_at)
    SELECT ticket_id, source_thread_key, source_channel, source_chat_id, 'owner', requester_id, created_at
    FROM tickets;

CREATE TABLE IF NOT EXISTS worker_heartbeats (
    ticket_id TEXT PRIMARY KEY REFERENCES tickets(ticket_id) ON DELETE CASCADE,
    worker_session_key TEXT NOT NULL,
    phase TEXT NOT NULL,
    last_heartbeat_at REAL NOT NULL,
    last_tool_name TEXT NOT NULL DEFAULT '',
    consecutive_tool_errors INTEGER NOT NULL DEFAULT 0,
    last_error_signature TEXT NOT NULL DEFAULT '',
    iteration INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0.0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    recent_actions_json TEXT NOT NULL DEFAULT '[]',
    touched_files_json TEXT NOT NULL DEFAULT '[]',
    stagnant_verifications INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS heartbeats_last ON worker_heartbeats(last_heartbeat_at);

CREATE TABLE IF NOT EXISTS policy_audit_log (
    audit_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    thread_key TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    admission_verdict TEXT NOT NULL,
    policy_mode TEXT NOT NULL,
    policy_action TEXT NOT NULL,
    would_accept INTEGER NOT NULL,
    reason TEXT NOT NULL,
    ticket_id TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS audits_created ON policy_audit_log(created_at);
CREATE INDEX IF NOT EXISTS audits_mode_created ON policy_audit_log(policy_mode, created_at);
"""

_ORPHAN_STATUSES = (TicketStatus.DISPATCHED, TicketStatus.RUNNING, TicketStatus.VERIFYING)
# 关闭时已退回的输入、或追问已落库但来不及派发的工单也需要恢复。
# 保留未派发的本地 OPEN 工单，显式取消及 Watchdog 熔断不自动重启。
_ORPHAN_FILTER = """
    status IN (?, ?, ?) OR (
        (status IN ('open', 'candidate_ready', 'verification_failed')
         OR (status = 'interrupted_recoverable' AND blocked_reason IN ('interrupted', 'shutdown')))
        AND EXISTS (
            SELECT 1 FROM ticket_events AS e WHERE e.ticket_id = tickets.ticket_id
            AND e.state IN ('delivered', 'read')
            AND (tickets.status != 'open' OR e.role != 'initial' OR e.state = 'read')
        )
    )
"""
_FOLLOWUP_STATUSES = (*ACTIVE_TICKET_STATUSES, TicketStatus.CANDIDATE_READY, TicketStatus.VERIFICATION_FAILED)
_ACTIVE_SUBSCRIPTIONS = f"""
    FROM ticket_subscriptions AS s JOIN tickets AS t ON t.ticket_id = s.ticket_id
    WHERE s.active = 1 AND t.status IN ({", ".join("?" for _ in _FOLLOWUP_STATUSES)})
"""
_TICKET_FIELDS = {
    "status",
    "base_sha",
    "repair_worktree",
    "attempt_count",
    "cost_usd",
    "total_tokens",
    "result_summary",
    "blocked_reason",
    "evidence",
    "external_ref",
    "metadata",
}


def _async_method[**P, T](method: Callable[P, T]) -> Callable[P, Awaitable[T]]:
    @wraps(method)
    async def run(*args: P.args, **kwargs: P.kwargs) -> T:
        return await asyncio.to_thread(method, *args, **kwargs)

    return run


def _encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _event(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["payload"] = json.loads(data.pop("payload_json"))
    return data


def _ticket_event(row: sqlite3.Row) -> TicketEventRecord:
    data = dict(row)
    data["role"] = TicketEventRole(data["role"])
    data["state"] = TicketEventState(data["state"])
    return TicketEventRecord(**data)


def _ticket(row: sqlite3.Row) -> TicketRecord:
    data = dict(row)
    data["kind"] = TicketKind(data["kind"])
    data["status"] = TicketStatus(data["status"])
    data["acceptance_commands"] = tuple(json.loads(data.pop("acceptance_commands_json")))
    data["external_ref"] = json.loads(data.pop("external_ref_json"))
    data["metadata"] = json.loads(data.pop("metadata_json"))
    evidence = data.pop("evidence_json")
    data["evidence"] = CandidateEvidence.from_dict(json.loads(evidence)) if evidence is not None else None
    return TicketRecord(**data)


def _heartbeat(row: sqlite3.Row) -> WorkerHeartbeat:
    data = dict(row)
    data["recent_actions"] = tuple(json.loads(data.pop("recent_actions_json")))
    data["touched_files"] = tuple(json.loads(data.pop("touched_files_json")))
    return WorkerHeartbeat(**data)


def _audit(row: sqlite3.Row) -> PolicyAuditRecord:
    data = dict(row)
    data["actor_role"] = ActorRole(data["actor_role"])
    data["admission_verdict"] = AdmissionVerdict(data["admission_verdict"])
    data["policy_action"] = PolicyAction(data["policy_action"])
    data["would_accept"] = bool(data["would_accept"])
    return PolicyAuditRecord(**data)


class OrchestratorStore:
    """每个实例持有一个连接。锁覆盖整个事务，所有 *_async 方法均在进入锁前切换线程。"""

    def __init__(self, db_path: str | Path) -> None:
        path = Path(db_path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = path.resolve()
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level="IMMEDIATE")
        self._conn.row_factory = sqlite3.Row
        try:
            with self._conn:
                self._conn.executescript(_SCHEMA)
                self._ensure_inbox()
                columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(worker_heartbeats)")}
                for name, definition in (
                    ("recent_actions_json", "TEXT NOT NULL DEFAULT '[]'"),
                    ("touched_files_json", "TEXT NOT NULL DEFAULT '[]'"),
                    ("stagnant_verifications", "INTEGER NOT NULL DEFAULT 0"),
                ):
                    if name not in columns:
                        self._conn.execute(f"ALTER TABLE worker_heartbeats ADD COLUMN {name} {definition}")
        except sqlite3.Error:
            self._conn.close()
            raise

    def _ensure_inbox(self) -> None:
        # SQLite 不能原地修改 CHECK。只在首次升级时重建旧表，沿用建库事务的写锁。
        table = self._conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='event_inbox'").fetchone()
        legacy = table is not None and "'denied'" not in table["sql"]
        if legacy:
            self._conn.execute("ALTER TABLE event_inbox RENAME TO event_inbox_legacy")
        self._conn.execute(_INBOX_SCHEMA)
        if legacy:
            self._conn.execute("INSERT INTO event_inbox SELECT * FROM event_inbox_legacy")
            self._conn.execute("DROP TABLE event_inbox_legacy")
        self._conn.execute("CREATE INDEX IF NOT EXISTS events_created ON event_inbox(created_at)")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS events_status_created ON event_inbox(processing_status, created_at)"
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> OrchestratorStore:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    @contextmanager
    def ticket_transaction(self) -> Iterator[None]:
        """工单与双账本共用写事务。读版本号前取得写锁，嵌套调用只由最外层提交。"""
        with self._lock:
            if self._conn.in_transaction:
                yield
            else:
                with self._conn:
                    self._conn.execute("BEGIN IMMEDIATE")
                    yield

    def _recent_rows(self, table: str, column: str, value: str | None, limit: int) -> list[sqlite3.Row]:
        """表名、列名仅由下方三个列表方法指定，过滤值与条数通过参数绑定。"""
        query = f"SELECT * FROM {table}"
        params: list[Any] = []
        if value is not None:
            query += f" WHERE {column} = ?"
            params.append(value)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        with self._lock:
            return self._conn.execute(query, (*params, limit)).fetchall()

    def record_inbound_event(self, event: TriggerEvent) -> bool:
        """仅幂等键重复时返回 False，保留首次入库的原文和处理状态。"""
        data = event.to_dict()
        data["payload_json"] = _encode(data.pop("payload"))
        data["updated_at"] = time.time()
        with self._lock, self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO event_inbox (
                    event_id, idempotency_key, source_kind, event_kind, channel, chat_id, thread_key, actor_id,
                    actor_role, title, raw_text, payload_json, message_id, reply_to_chat_id, created_at, updated_at
                ) VALUES (
                    :event_id, :idempotency_key, :source_kind, :event_kind, :channel, :chat_id, :thread_key, :actor_id,
                    :actor_role, :title, :raw_text, :payload_json, :message_id, :reply_to_chat_id,
                    :created_at, :updated_at
                ) ON CONFLICT(idempotency_key) DO NOTHING
                """,
                data,
            )
            return cursor.rowcount == 1

    def update_event_status(
        self,
        event_id: str,
        *,
        admission_verdict: AdmissionVerdict | None = None,
        policy_action: PolicyAction | None = None,
        processing_status: str | None = None,
        ticket_id: str | None = None,
        clear_ticket_id: bool = False,
        error: str | None = None,
    ) -> None:
        """仅更新非 None 的字段，传入空字符串可清除错误信息。"""
        if processing_status is not None and processing_status not in _PROCESSING_STATUSES:
            raise ValueError(f"Unknown processing_status: {processing_status}")
        if admission_verdict is not None:
            admission_verdict = AdmissionVerdict(admission_verdict)
        if policy_action is not None:
            policy_action = PolicyAction(policy_action)
        with self._lock, self._conn:
            cursor = self._conn.execute(
                """
                UPDATE event_inbox SET admission_verdict = COALESCE(?, admission_verdict),
                    policy_action = COALESCE(?, policy_action), processing_status = COALESCE(?, processing_status),
                    ticket_id = CASE WHEN ? THEN NULL ELSE COALESCE(?, ticket_id) END,
                    error = COALESCE(?, error), updated_at = ?
                WHERE event_id = ?
                """,
                (admission_verdict, policy_action, processing_status, clear_ticket_id, ticket_id, error, time.time(), event_id),
            )
            if cursor.rowcount == 0:
                raise ValueError(f"Unknown event: {event_id}")

    def get_event(self, event_id: str) -> dict[str, Any] | None:
        """返回含已解码 payload 和处理状态的收件箱记录。"""
        with self._lock:
            row = self._conn.execute("SELECT * FROM event_inbox WHERE event_id = ?", (event_id,)).fetchone()
        return _event(row) if row else None

    def list_events(self, limit: int = 50, processing_status: str | None = None) -> list[dict[str, Any]]:
        return [_event(row) for row in self._recent_rows("event_inbox", "processing_status", processing_status, limit)]

    def create_ticket(
        self,
        *,
        kind: TicketKind,
        title: str,
        goal: str,
        source_channel: str,
        source_chat_id: str,
        source_thread_key: str,
        requester_id: str,
        repo: str = "",
        base_sha: str = "",
        acceptance_commands: Sequence[str] = (),
        worker_session_key: str = "",
        external_ref: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
        bind_subscription: bool = True,
    ) -> TicketRecord:
        """创建 OPEN 工单，默认在同一个事务中绑定非空来源线程。"""
        commands = _encode(acceptance_commands)
        ref = _encode(external_ref or {})
        meta = _encode(metadata or {})
        with self.ticket_transaction():
            now = time.time()
            # 短 ID 可能碰撞，仅在主键冲突时重新生成。
            for _ in range(3):
                ticket_id = f"T-{uuid.uuid4().hex[:8]}"
                row = self._conn.execute(
                    """
                    INSERT INTO tickets (
                        ticket_id, kind, status, title, goal, source_channel, source_chat_id, source_thread_key,
                        requester_id, repo, base_sha, acceptance_commands_json, worker_session_key,
                        external_ref_json, metadata_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(ticket_id) DO NOTHING RETURNING *
                    """,
                    (
                        ticket_id,
                        TicketKind(kind),
                        TicketStatus.OPEN,
                        title,
                        goal,
                        source_channel,
                        source_chat_id,
                        source_thread_key,
                        requester_id,
                        repo,
                        base_sha,
                        commands,
                        worker_session_key or f"worker:{ticket_id}",
                        ref,
                        meta,
                        now,
                        now,
                    ),
                ).fetchone()
                if row is not None:
                    self.link_ticket_thread(
                        ticket_id, source_thread_key, channel=source_channel, chat_id=source_chat_id,
                        link_mode="owner", linked_by=requester_id, bind_subscription=bind_subscription,
                    )
                    return _ticket(row)
            raise RuntimeError("Could not allocate a unique ticket ID")

    def get_ticket(self, ticket_id: str) -> TicketRecord | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
        return _ticket(row) if row else None

    def list_tickets(self, status: TicketStatus | None = None, limit: int = 100) -> list[TicketRecord]:
        return [_ticket(row) for row in self._recent_rows("tickets", "status", status, limit)]

    def update_ticket(self, ticket_id: str, *, restore_subscriptions: bool = False, **fields: Any) -> TicketRecord:
        """覆盖指定字段，包括用量和完整 JSON 对象。增量计费请用 add_ticket_usage。"""
        unknown = fields.keys() - _TICKET_FIELDS
        if unknown:
            raise ValueError(f"Unsupported ticket fields: {sorted(unknown)}")
        if "status" in fields:
            fields["status"] = TicketStatus(fields["status"])
        if "evidence" in fields:
            evidence = fields.pop("evidence")
            if evidence is not None and not isinstance(evidence, CandidateEvidence):
                raise ValueError("evidence must be CandidateEvidence or None")
            fields["evidence_json"] = _encode(evidence.to_dict()) if evidence is not None else None
        for name in ("external_ref", "metadata"):
            if name in fields:
                if not isinstance(fields[name], dict):
                    raise ValueError(f"{name} must be a dict")
                fields[f"{name}_json"] = _encode(fields.pop(name))

        with self.ticket_transaction():
            fields["updated_at"] = time.time()
            assignments = ", ".join(f"{name} = ?" for name in fields)
            row = self._conn.execute(
                f"UPDATE tickets SET {assignments} WHERE ticket_id = ? RETURNING *",
                (*fields.values(), ticket_id),
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown ticket: {ticket_id}")
            if fields.get("status") in TERMINAL_TICKET_STATUSES:
                self._deactivate_subscriptions(ticket_id, fields["updated_at"])
            elif restore_subscriptions:
                # cancel_ticket 会解绑线程。恢复时只激活仍归该工单的记录，不抢占已改绑的线程。
                self._conn.execute(
                    "UPDATE ticket_subscriptions SET active = 1, updated_at = ? WHERE ticket_id = ? AND active = 0",
                    (fields["updated_at"], ticket_id),
                )
            return _ticket(row)

    def append_ticket_event(
        self,
        ticket_id: str,
        event_id: str,
        role: TicketEventRole,
        content: str,
        *,
        actor_id: str = "",
        thread_key: str = "",
        state: TicketEventState = TicketEventState.DELIVERED,
    ) -> TicketEventRecord:
        with self.ticket_transaction():
            row = self._conn.execute(
                "SELECT * FROM ticket_events WHERE ticket_id = ? AND event_id = ?", (ticket_id, event_id)
            ).fetchone()
            if row is not None:
                return _ticket_event(row)
            now = time.time()
            row = self._conn.execute(
                """
                INSERT INTO ticket_events (
                    ticket_id, event_id, seq, role, state, actor_id, thread_key, content, created_at, updated_at,
                    reroute_count
                ) SELECT ?, ?, COALESCE(MAX(seq), 0) + 1, ?, ?, ?, ?, ?, ?, ?,
                    COALESCE((SELECT MAX(reroute_count) FROM ticket_events WHERE event_id = ?), 0)
                  FROM ticket_events WHERE ticket_id = ? RETURNING *
                """,
                (
                    ticket_id,
                    event_id,
                    TicketEventRole(role),
                    TicketEventState(state),
                    actor_id,
                    thread_key,
                    content,
                    now,
                    now,
                    event_id,
                    ticket_id,
                ),
            ).fetchone()
            return _ticket_event(row)

    def return_followup(self, ticket_id: str, event_id: str, reason: str) -> TicketEventRecord:
        """校验与标记共用写锁。事件被改派到另一张工单后也不能再次退回。"""
        if not reason.strip():
            raise ValueError("退回原因不能为空")
        with self.ticket_transaction():
            row = self._conn.execute(
                "SELECT * FROM ticket_events WHERE ticket_id = ? AND event_id = ?", (ticket_id, event_id)
            ).fetchone()
            if not row or row["role"] != TicketEventRole.FOLLOWUP:
                raise ValueError("只能退回当前工单的 followup 事件，不能退回 initial 或其他工单的事件")
            if row["reroute_count"] or self._conn.execute(
                "SELECT 1 FROM ticket_events WHERE event_id = ? AND reroute_count >= 1", (event_id,)
            ).fetchone():
                raise ValueError("该事件已退回过一次，请在当前上下文内直接答复或说明边界")
            if row["state"] != TicketEventState.READ:
                raise ValueError("只能退回本轮已读且尚未处理的追问")
            return self.mark_ticket_events_state(
                ticket_id, [event_id], TicketEventState.RETURNED, increment_reroute=True, return_reason=reason
            )[0]

    def mark_ticket_events_state(
        self,
        ticket_id: str,
        event_ids: Sequence[str],
        state: TicketEventState,
        *,
        superseded_by: str | None = None,
        return_reason: str | None = None,
        increment_reroute: bool = False,
    ) -> list[TicketEventRecord]:
        if not event_ids:
            return []
        placeholders = ", ".join("?" for _ in event_ids)
        with self.ticket_transaction():
            rows = self._conn.execute(
                f"""
                UPDATE ticket_events SET state = ?, superseded_by = COALESCE(?, superseded_by),
                    return_reason = COALESCE(?, return_reason), reroute_count = reroute_count + ?, updated_at = ?
                WHERE ticket_id = ? AND event_id IN ({placeholders}) RETURNING *
                """,
                (
                    TicketEventState(state),
                    superseded_by,
                    return_reason,
                    int(increment_reroute),
                    time.time(),
                    ticket_id,
                    *event_ids,
                ),
            ).fetchall()
            return sorted(map(_ticket_event, rows), key=lambda event: event.seq)

    def supersede_ticket_events(
        self, ticket_id: str, target_event_ids: Sequence[str], *, superseded_by_event_id: str
    ) -> list[TicketEventRecord]:
        return self.mark_ticket_events_state(
            ticket_id, target_event_ids, TicketEventState.SUPERSEDED, superseded_by=superseded_by_event_id
        )

    def list_ticket_events(
        self, ticket_id: str, *, states: Sequence[TicketEventState] | None = None
    ) -> list[TicketEventRecord]:
        query = "SELECT * FROM ticket_events WHERE ticket_id = ?"
        params = [ticket_id]
        if states is not None:
            if not states:
                return []
            query += " AND state IN (" + ", ".join("?" for _ in states) + ")"
            params.extend(states)
        with self._lock:
            rows = self._conn.execute(query + " ORDER BY seq", params).fetchall()
        return list(map(_ticket_event, rows))

    def list_active_decisions(self, ticket_id: str) -> list[TicketEventRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM ticket_events WHERE ticket_id = ? AND role IN ('initial', 'followup', 'guidance')
                    AND state NOT IN ('returned', 'superseded') ORDER BY seq
                """,
                (ticket_id,),
            ).fetchall()
        return list(map(_ticket_event, rows))

    def has_unprocessed_events(self, ticket_id: str) -> bool:
        with self._lock:
            return (
                self._conn.execute(
                    "SELECT 1 FROM ticket_events WHERE ticket_id = ? AND state = 'delivered' LIMIT 1", (ticket_id,)
                ).fetchone()
                is not None
            )

    def finish_read_events(self, ticket_id: str, *, replay: bool = False) -> None:
        """每个工单只有一个执行中的轮次。只结算仍为 READ 的输入，保留撤销和退回状态。"""
        state = TicketEventState.DELIVERED if replay else TicketEventState.PROCESSED
        with self.ticket_transaction():
            self._conn.execute(
                "UPDATE ticket_events SET state = ?, updated_at = ? WHERE ticket_id = ? AND state = 'read'",
                (state, time.time(), ticket_id),
            )

    def save_ticket_artifact(
        self, ticket_id: str, kind: str, content_text: str, *, content_path: str | Path = "", summary: str = ""
    ) -> TicketArtifact:
        data = content_text.encode("utf-8")
        digest = hashlib.sha256(data).hexdigest()
        with self.ticket_transaction():
            latest = self.get_latest_artifact(ticket_id)
            if latest and latest.sha256 == digest:
                return replace(latest, is_new_version=False)
            version = latest.version + 1 if latest else 1
            if content_path:
                path = Path(content_path).expanduser().absolute()
                if path.is_dir() or not path.suffix:
                    path /= f"v{version}.md"
                elif self._conn.execute(
                    "SELECT 1 FROM ticket_artifacts WHERE ticket_id = ? AND content_path = ?", (ticket_id, str(path))
                ).fetchone():
                    path = path.with_stem(f"{path.stem}-v{version}")
                if path.resolve() != path:
                    raise ValueError("Unexpected link in artifact path")
                content_path = str(path)
            artifact = TicketArtifact(ticket_id, version, kind, content_text, str(content_path), digest, summary)
            self._conn.execute(
                """
                INSERT INTO ticket_artifacts (ticket_id, version, kind, content_text, content_path, sha256, summary, created_at)
                VALUES (:ticket_id, :version, :kind, :content_text, :content_path, :sha256, :summary, :created_at)
                """,
                asdict(artifact),
            )
            if content_path:
                path.parent.mkdir(parents=True, exist_ok=True)
                temp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
                try:
                    temp.write_bytes(data)
                    temp.replace(path)
                finally:
                    temp.unlink(missing_ok=True)
            return artifact

    def get_latest_artifact(self, ticket_id: str) -> TicketArtifact | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM ticket_artifacts WHERE ticket_id = ? ORDER BY version DESC LIMIT 1", (ticket_id,)
            ).fetchone()
        return TicketArtifact(**row) if row else None

    def list_ticket_artifacts(self, ticket_id: str) -> list[TicketArtifact]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM ticket_artifacts WHERE ticket_id = ? ORDER BY version", (ticket_id,)
            ).fetchall()
        return [TicketArtifact(**row) for row in rows]

    def add_ticket_usage(self, ticket_id: str, cost_usd: float, total_tokens: int) -> TicketRecord:
        """在数据库内原子累加费用和 Token，返回本次写入后的快照。"""
        with self._lock, self._conn:
            row = self._conn.execute(
                """
                UPDATE tickets SET cost_usd = cost_usd + ?, total_tokens = total_tokens + ?, updated_at = ?
                WHERE ticket_id = ? RETURNING *
                """,
                (cost_usd, total_tokens, time.time(), ticket_id),
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown ticket: {ticket_id}")
            return _ticket(row)

    def link_ticket_thread(
        self,
        ticket_id: str,
        thread_key: str,
        *,
        channel: str = "",
        chat_id: str = "",
        link_mode: str = "attached",
        linked_by: str = "",
        bind_subscription: bool = False,
    ) -> None:
        """引用只提供背景。重复引用不会降级已有的归属或续接关系。"""
        if link_mode not in ("owner", "attached", "reference_only"):
            raise ValueError(f"Unknown link mode: {link_mode}")
        if bind_subscription and link_mode == "reference_only":
            raise ValueError("A read-only reference cannot own a subscription")
        with self.ticket_transaction():
            now = time.time()
            self._conn.execute(
                """
                INSERT INTO ticket_links (ticket_id, thread_key, channel, chat_id, link_mode, linked_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ticket_id, thread_key) DO UPDATE SET
                    channel = excluded.channel, chat_id = excluded.chat_id, link_mode = excluded.link_mode,
                    linked_by = excluded.linked_by, created_at = excluded.created_at
                WHERE ticket_links.link_mode = 'reference_only' AND excluded.link_mode = 'attached'
                """,
                (ticket_id, thread_key, channel, chat_id, link_mode, linked_by, now),
            )
            if bind_subscription and thread_key:
                if not self.is_thread_authorized_for_ticket(ticket_id, channel, chat_id, thread_key):
                    raise ValueError("Ticket link belongs to another source")
                self._bind_subscription(thread_key, ticket_id, now)

    def list_ticket_links(self, ticket_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM ticket_links WHERE ticket_id = ? ORDER BY created_at, rowid", (ticket_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def is_thread_authorized_for_ticket(
        self, ticket_id: str, channel: str, chat_id: str, thread_key: str
    ) -> bool:
        # 原始来源在建单或旧库升级时均写入 owner。来源已知时不能仅凭相同的 thread_key 续接。
        with self._lock:
            row = self._conn.execute(
                """
                SELECT 1 FROM ticket_links WHERE ticket_id = ? AND thread_key = ?
                    AND link_mode IN ('owner', 'attached')
                    AND (channel = '' OR channel = ?) AND (chat_id = '' OR chat_id = ?)
                """,
                (ticket_id, thread_key, channel, chat_id),
            ).fetchone()
        return row is not None

    def ticket_memory(self, ticket: TicketRecord) -> dict[str, Any]:
        """Router 的摘要和查询共用同一份有效账本，不读取成果正文。"""
        tid = ticket.ticket_id
        with self._lock:
            decisions = self.list_active_decisions(tid)
            links = self.list_ticket_links(tid)
            version = self._conn.execute(
                "SELECT MAX(version) FROM ticket_artifacts WHERE ticket_id = ?", (tid,)
            ).fetchone()[0]
        return {
            "ticket_id": tid,
            "kind": ticket.kind.value,
            "status": ticket.status.value,
            "title": ticket.title[:120],
            "goal": ticket.goal[:240],
            "active_constraints": [e.content[:240] for e in decisions if e.role != TicketEventRole.INITIAL],
            "source_thread_key": ticket.source_thread_key,
            "linked_threads": [link["thread_key"] for link in links],
            "latest_artifact_version": version,
        }

    def build_router_memory_digest(
        self, channel: str, chat_id: str, thread_key: str, *, limit: int = 8
    ) -> list[dict[str, Any]]:
        """优先保留本话题主订阅和关联任务，再按同会话、全局最近更新的顺序补足。"""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT t.*, (s.ticket_id IS NOT NULL) AS subscribed
                FROM tickets AS t
                LEFT JOIN ticket_subscriptions AS s
                    ON s.thread_key = ? AND s.ticket_id = t.ticket_id AND s.active = 1
                LEFT JOIN ticket_links AS l ON l.thread_key = ? AND l.ticket_id = t.ticket_id
                WHERE t.status != 'cancelled' OR l.ticket_id IS NOT NULL
                ORDER BY subscribed DESC, (l.ticket_id IS NOT NULL) DESC,
                    (t.source_channel = ? AND t.source_chat_id = ?) DESC, t.updated_at DESC, t.rowid DESC
                LIMIT ?
                """,
                (thread_key, thread_key, channel, chat_id, max(0, limit)),
            ).fetchall()
            result = []
            for row in rows:
                data = dict(row)
                subscribed = data.pop("subscribed")
                ticket = _ticket(data)
                summary = self.ticket_memory(ticket)
                summary["subscribed"] = bool(subscribed and ticket.status in _FOLLOWUP_STATUSES)
                result.append(summary)
            return result

    def _bind_subscription(self, thread_key: str, ticket_id: str, now: float) -> None:
        self._conn.execute(
            """
            INSERT INTO ticket_subscriptions (thread_key, ticket_id, active, created_at, updated_at)
            VALUES (?, ?, 1, ?, ?)
            ON CONFLICT(thread_key) DO UPDATE SET
                ticket_id = excluded.ticket_id, active = 1, updated_at = excluded.updated_at
            """,
            (thread_key, ticket_id, now, now),
        )

    def bind_subscription(self, thread_key: str, ticket_id: str) -> None:
        with self._lock, self._conn:
            self._bind_subscription(thread_key, ticket_id, time.time())

    def unbind_subscription(self, thread_key: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE ticket_subscriptions SET active = 0, updated_at = ? WHERE thread_key = ?",
                (time.time(), thread_key),
            )

    def _deactivate_subscriptions(self, ticket_id: str, now: float) -> None:
        self._conn.execute(
            "UPDATE ticket_subscriptions SET active = 0, updated_at = ? WHERE ticket_id = ? AND active = 1",
            (now, ticket_id),
        )

    def deactivate_ticket_subscriptions(self, ticket_id: str) -> None:
        with self._lock, self._conn:
            self._deactivate_subscriptions(ticket_id, time.time())

    def find_active_subscription(self, thread_key: str) -> TicketRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT t.* " + _ACTIVE_SUBSCRIPTIONS + " AND s.thread_key = ?",
                (*_FOLLOWUP_STATUSES, thread_key),
            ).fetchone()
        return _ticket(row) if row else None

    def list_ticket_subscriptions(self, ticket_id: str) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT s.thread_key " + _ACTIVE_SUBSCRIPTIONS + " AND s.ticket_id = ? ORDER BY s.thread_key",
                (*_FOLLOWUP_STATUSES, ticket_id),
            ).fetchall()
            return [row["thread_key"] for row in rows]

    def upsert_heartbeat(self, hb: WorkerHeartbeat) -> None:
        """保存最新心跳快照，迟到的旧心跳不会覆盖新状态。"""
        data = asdict(hb)
        data["recent_actions_json"] = _encode(data.pop("recent_actions")[-12:])
        data["touched_files_json"] = _encode(data.pop("touched_files"))
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO worker_heartbeats (
                    ticket_id, worker_session_key, phase, last_heartbeat_at, last_tool_name,
                    consecutive_tool_errors, last_error_signature, iteration, cost_usd, total_tokens,
                    recent_actions_json, touched_files_json, stagnant_verifications
                ) VALUES (
                    :ticket_id, :worker_session_key, :phase, :last_heartbeat_at, :last_tool_name,
                    :consecutive_tool_errors, :last_error_signature, :iteration, :cost_usd, :total_tokens,
                    :recent_actions_json, :touched_files_json, :stagnant_verifications
                )
                ON CONFLICT(ticket_id) DO UPDATE SET
                    worker_session_key = excluded.worker_session_key, phase = excluded.phase,
                    last_heartbeat_at = excluded.last_heartbeat_at, last_tool_name = excluded.last_tool_name,
                    consecutive_tool_errors = excluded.consecutive_tool_errors,
                    last_error_signature = excluded.last_error_signature, iteration = excluded.iteration,
                    cost_usd = excluded.cost_usd, total_tokens = excluded.total_tokens,
                    recent_actions_json = excluded.recent_actions_json, touched_files_json = excluded.touched_files_json,
                    stagnant_verifications = excluded.stagnant_verifications
                WHERE excluded.last_heartbeat_at >= worker_heartbeats.last_heartbeat_at
                """,
                data,
            )

    def get_heartbeat(self, ticket_id: str) -> WorkerHeartbeat | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM worker_heartbeats WHERE ticket_id = ?", (ticket_id,)).fetchone()
        return _heartbeat(row) if row else None

    def list_heartbeats(self) -> list[WorkerHeartbeat]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM worker_heartbeats ORDER BY last_heartbeat_at DESC").fetchall()
        return [_heartbeat(row) for row in rows]

    def delete_heartbeat(self, ticket_id: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM worker_heartbeats WHERE ticket_id = ?", (ticket_id,))

    def record_policy_audit(self, record: PolicyAuditRecord) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO policy_audit_log (
                    audit_id, event_id, thread_key, actor_id, actor_role, admission_verdict,
                    policy_mode, policy_action, would_accept, reason, ticket_id, created_at
                ) VALUES (
                    :audit_id, :event_id, :thread_key, :actor_id, :actor_role, :admission_verdict,
                    :policy_mode, :policy_action, :would_accept, :reason, :ticket_id, :created_at
                )
                """,
                asdict(record),
            )

    def list_policy_audits(self, limit: int = 100, policy_mode: str | None = None) -> list[PolicyAuditRecord]:
        return [_audit(row) for row in self._recent_rows("policy_audit_log", "policy_mode", policy_mode, limit)]

    def find_orphaned_tickets(self) -> list[TicketRecord]:
        """启动恢复使用，调用前应确保旧进程已退出。"""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM tickets WHERE {_ORPHAN_FILTER} ORDER BY created_at, rowid",
                _ORPHAN_STATUSES,
            ).fetchall()
        return [_ticket(row) for row in rows]

    def mark_orphans_recoverable(self, reason: str = "process_restart") -> list[TicketRecord]:
        """一次条件更新只返回本次标记的工单，保留订阅、证据和已记账的用量。"""
        with self.ticket_transaction():
            rows = self._conn.execute(
                f"""
                UPDATE tickets SET status = ?, blocked_reason = ?, updated_at = ?
                WHERE {_ORPHAN_FILTER} RETURNING *
                """,
                (TicketStatus.INTERRUPTED_RECOVERABLE, reason, time.time(), *_ORPHAN_STATUSES),
            ).fetchall()
            for row in rows:
                self.finish_read_events(row["ticket_id"], replay=True)
            return [_ticket(row) for row in rows]

    def get_summary_stats(self) -> dict[str, Any]:
        """从同一读快照统计，活跃订阅仅计入当前可接收追问的线程。"""
        with self._lock, self._conn:
            self._conn.execute("BEGIN")
            totals = self._conn.execute(
                f"""
                SELECT (SELECT COUNT(*) FROM event_inbox) AS events_total,
                       (SELECT COUNT(*) FROM policy_audit_log) AS policy_audits_total,
                       (SELECT COUNT(*) {_ACTIVE_SUBSCRIPTIONS}) AS active_subscriptions,
                       COUNT(*) AS tickets_total, TOTAL(cost_usd) AS total_cost_usd,
                       COALESCE(SUM(total_tokens), 0) AS total_tokens
                FROM tickets
                """,
                _FOLLOWUP_STATUSES,
            ).fetchone()
            by_status = self._conn.execute("SELECT status, COUNT(*) FROM tickets GROUP BY status").fetchall()
            return {**totals, "tickets_by_status": dict(by_status)}

    close_async = _async_method(close)
    record_inbound_event_async = _async_method(record_inbound_event)
    update_event_status_async = _async_method(update_event_status)
    get_event_async = _async_method(get_event)
    list_events_async = _async_method(list_events)
    create_ticket_async = _async_method(create_ticket)
    get_ticket_async = _async_method(get_ticket)
    list_tickets_async = _async_method(list_tickets)
    update_ticket_async = _async_method(update_ticket)
    append_ticket_event_async = _async_method(append_ticket_event)
    mark_ticket_events_state_async = _async_method(mark_ticket_events_state)
    supersede_ticket_events_async = _async_method(supersede_ticket_events)
    list_ticket_events_async = _async_method(list_ticket_events)
    list_active_decisions_async = _async_method(list_active_decisions)
    has_unprocessed_events_async = _async_method(has_unprocessed_events)
    finish_read_events_async = _async_method(finish_read_events)
    save_ticket_artifact_async = _async_method(save_ticket_artifact)
    get_latest_artifact_async = _async_method(get_latest_artifact)
    list_ticket_artifacts_async = _async_method(list_ticket_artifacts)
    add_ticket_usage_async = _async_method(add_ticket_usage)
    link_ticket_thread_async = _async_method(link_ticket_thread)
    list_ticket_links_async = _async_method(list_ticket_links)
    is_thread_authorized_for_ticket_async = _async_method(is_thread_authorized_for_ticket)
    build_router_memory_digest_async = _async_method(build_router_memory_digest)
    bind_subscription_async = _async_method(bind_subscription)
    unbind_subscription_async = _async_method(unbind_subscription)
    deactivate_ticket_subscriptions_async = _async_method(deactivate_ticket_subscriptions)
    find_active_subscription_async = _async_method(find_active_subscription)
    upsert_heartbeat_async = _async_method(upsert_heartbeat)
    get_heartbeat_async = _async_method(get_heartbeat)
    list_heartbeats_async = _async_method(list_heartbeats)
    delete_heartbeat_async = _async_method(delete_heartbeat)
    record_policy_audit_async = _async_method(record_policy_audit)
    list_policy_audits_async = _async_method(list_policy_audits)
    find_orphaned_tickets_async = _async_method(find_orphaned_tickets)
    mark_orphans_recoverable_async = _async_method(mark_orphans_recoverable)
    get_summary_stats_async = _async_method(get_summary_stats)
