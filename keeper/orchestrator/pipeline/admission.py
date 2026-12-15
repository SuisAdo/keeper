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
)


class EventAdmissionFilter:
    def __init__(self, config: OrchestratorPolicyConfig, store: OrchestratorStore) -> None:
        self.config = config
        self.store = store

    def classify(self, event: TriggerEvent) -> AdmissionResult:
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

        if ticket := self.store.find_active_subscription(event.thread_key):
            return AdmissionResult(
                AdmissionVerdict.SUBSCRIBED_THREAD, "active_subscription", subscribed_ticket_id=ticket.ticket_id
            )
        if event.source_kind == EventSourceKind.CRON and event.event_kind == EventKind.CRON_TICK:
            return AdmissionResult(AdmissionVerdict.EXPLICIT_COMMAND, "scheduled_job")
        if (
            event.payload.get("mentioned_bot") is True
            or event.source_kind == EventSourceKind.CLI
            or event.payload.get("chat_type") == "dm"
        ):
            return AdmissionResult(AdmissionVerdict.EXPLICIT_COMMAND, "direct_mention_or_dm")

        if event.event_kind in (EventKind.CI_FAILED, EventKind.ISSUE_OPENED):
            return AdmissionResult(
                AdmissionVerdict.INFERRED_CANDIDATE, "proactive_event", matched_signals=(event.event_kind.value,)
            )
        if event.event_kind in (EventKind.IM_MESSAGE, EventKind.ISSUE_COMMENTED, EventKind.PR_COMMENTED):
            content = f"{event.title}\n{event.raw_text}".casefold()
            signals = [k for k in self.config.proactive_keywords if k.strip() and k.casefold() in content]
            signals.extend(name for name, pattern in _STACK_SIGNALS if pattern.search(content))
            if signals:
                return AdmissionResult(
                    AdmissionVerdict.INFERRED_CANDIDATE, "text_signal", matched_signals=tuple(dict.fromkeys(signals))
                )
        return AdmissionResult(AdmissionVerdict.IGNORED, "no_actionable_signal")
