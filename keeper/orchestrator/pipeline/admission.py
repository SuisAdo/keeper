"""无模型调用的事件筛选。显式命令必须先于订阅匹配，交给策略层鉴权。"""

from __future__ import annotations

import re

from keeper.config.keeper import OrchestratorPolicyConfig

from ..models import AdmissionResult, AdmissionVerdict, EventKind, EventSourceKind, TriggerEvent
from ..store import OrchestratorStore

_COMMAND = re.compile(
    r"(?:(?:@[\w.-]+|<@!?[\w.-]+>)[,，:：]?\s*)?"
    r"(?ai:(/issue|/fix|/tickets|/status|/approve|/reject|/cancel|/stop))(?=\s|$)",
)
_STACK_SIGNALS = (
    ("traceback", re.compile(r"Traceback \(most recent call last\)", re.IGNORECASE)),
    ("assertionerror", re.compile(r"AssertionError", re.IGNORECASE)),
    ("exception", re.compile(r"Exception:", re.IGNORECASE)),
    ("exit_code", re.compile(r"exit code [1-9]", re.IGNORECASE)),
    ("panic", re.compile(r"(?a:\bPANIC\b)", re.IGNORECASE)),
    ("segmentation_fault", re.compile(r"Segmentation fault", re.IGNORECASE)),
)
_CODE_REFERENCE = re.compile(
    r"(?<![\w.-])[\w.-]+\.[a-z0-9]+(?::\d+|#L\d+)|(?<![a-z0-9_])(?:src|lib|app|tests?)[/\\][\w./\\-]+",
    re.IGNORECASE,
)
_FAILURE_CONTEXT = re.compile(
    r"复现|重现|报错|崩溃|闪退|无法|[^\s]失败|(?:出现|发现|遇到|有)(?:了)?(?:一?个)?\s*bug"
    r"|\b(?:repro(?:duce[ds]?|ducing)?|fails?|failed|failing|crashes|crashed|broken|throws?)\b"
    r"|\b[\w.-]+\s+crash\b|\bbug(?:\s+(?:in|on|when|with|report)\b|[:：])",
    re.IGNORECASE,
)
_RESOLVED = re.compile(r"已(?:经)?(?:修好|修复|解决|恢复|处理好)|没问题了|\b(?:resolved|fixed)\b", re.IGNORECASE)
_ACKNOWLEDGEMENT = re.compile(
    r"谢谢|多谢|感谢|辛苦了|你好|\b(?:thanks?|thank you|hello|hi)\b",
    re.IGNORECASE,
)


class EventAdmissionFilter:
    def __init__(self, config: OrchestratorPolicyConfig, store: OrchestratorStore) -> None:
        self.config = config
        self.store = store

    def classify(self, event: TriggerEvent, *, exclude_ticket_id: str | None = None) -> AdmissionResult:
        if event.actor_id in self.config.bot_actor_ids or "[Keeper]" in event.raw_text:
            return AdmissionResult(AdmissionVerdict.IGNORED, "self_echo")

        text = event.raw_text.strip()
        if match := _COMMAND.match(text):
            return AdmissionResult(
                AdmissionVerdict.EXPLICIT_COMMAND,
                "slash_command",
                command=match[1].lower(),
                command_args=text[match.end() :].strip(),
            )

        ticket = self.store.find_active_subscription(event.thread_key)
        if ticket and ticket.ticket_id != exclude_ticket_id:
            return AdmissionResult(
                AdmissionVerdict.SUBSCRIBED_THREAD, "active_subscription", subscribed_ticket_id=ticket.ticket_id
            )
        # 工单可能在同一轮完成并解绑。退回的用户追问仍须经过显式请求的权限检查，
        # 不能因含有 Bug 关键词就走 auto 模式的主动修复通道。
        if exclude_ticket_id and event.event_kind in (
            EventKind.IM_MESSAGE, EventKind.ISSUE_COMMENTED, EventKind.PR_COMMENTED, EventKind.SLASH_COMMAND
        ):
            return AdmissionResult(AdmissionVerdict.EXPLICIT_COMMAND, "rerouted_followup")
        if event.event_kind in (EventKind.ISSUE_COMMENTED, EventKind.PR_COMMENTED) and re.search(
            r"(?<![a-zA-Z0-9])T-[0-9a-f]{8}(?![a-zA-Z0-9])", text
        ):
            return AdmissionResult(AdmissionVerdict.EXPLICIT_COMMAND, "ticket_mention")
        if event.source_kind == EventSourceKind.CRON and event.event_kind == EventKind.CRON_TICK:
            return AdmissionResult(AdmissionVerdict.EXPLICIT_COMMAND, "scheduled_job")
        if (
            event.payload.get("mentioned_bot") is True
            or event.source_kind == EventSourceKind.CLI
            or event.payload.get("chat_type") == "dm"
        ):
            return AdmissionResult(AdmissionVerdict.EXPLICIT_COMMAND, "direct_mention_or_dm")

        return self._score_inferred(event)

    def _score_inferred(self, event: TriggerEvent) -> AdmissionResult:
        proactive = event.event_kind in (EventKind.CI_FAILED, EventKind.ISSUE_OPENED)
        if not proactive and event.event_kind not in (
            EventKind.IM_MESSAGE, EventKind.ISSUE_COMMENTED, EventKind.PR_COMMENTED
        ):
            return AdmissionResult(AdmissionVerdict.IGNORED, "no_actionable_signal")

        content = f"{event.title}\n{event.raw_text}".casefold()
        keywords = [k for k in self.config.proactive_keywords if k.strip() and k.casefold() in content]
        stack = [name for name, pattern in _STACK_SIGNALS if pattern.search(content)]
        code = bool(_CODE_REFERENCE.search(content))
        context = bool(_FAILURE_CONTEXT.search(content))
        # 每类弱信号只计一次，避免关键词堆叠。保留原有 matched_signals 的名称与顺序。
        score = 2 * (int(proactive) + len(stack)) + bool(keywords) + code + context
        signals = ([event.event_kind.value] if proactive else []) + keywords + stack
        if code:
            signals.append("code_reference")
        if context and not keywords:
            signals.append("failure_context")
        if not signals:
            return AdmissionResult(AdmissionVerdict.IGNORED, "no_actionable_signal")
        if not proactive and not stack and (_RESOLVED.search(content) or (not code and _ACKNOWLEDGEMENT.search(content))):
            score -= 2
        accepted = score >= self.config.min_inferred_score
        reason = "proactive_event" if proactive else "text_signal"
        return AdmissionResult(
            AdmissionVerdict.INFERRED_CANDIDATE if accepted else AdmissionVerdict.IGNORED,
            reason if accepted else "no_actionable_signal",
            matched_signals=tuple(dict.fromkeys(signals)),
            signal_score=score,
        )
