"""按角色、命令及主动响应模式决定事件去向。"""

from __future__ import annotations

from keeper.config.keeper import OrchestratorPolicyConfig

from ..models import (
    ActorRole,
    AdmissionResult,
    AdmissionVerdict,
    EventSourceKind,
    PolicyAction,
    PolicyDecision,
    TriggerEvent,
)


class OrchestratorPolicyGate:
    def __init__(self, config: OrchestratorPolicyConfig) -> None:
        self.config = config

    def resolve_role(self, event: TriggerEvent) -> ActorRole:
        if event.actor_role == ActorRole.SYSTEM or event.source_kind == EventSourceKind.CRON:
            return ActorRole.SYSTEM
        if event.actor_id in self.config.maintainers:
            return ActorRole.MAINTAINER
        if event.actor_id in self.config.contributors:
            return ActorRole.CONTRIBUTOR
        if event.actor_role in (ActorRole.MAINTAINER, ActorRole.CONTRIBUTOR):
            return event.actor_role
        return ActorRole.MEMBER

    def evaluate(self, event: TriggerEvent, admission: AdmissionResult) -> PolicyDecision:
        role = self.resolve_role(event)
        if admission.verdict == AdmissionVerdict.IGNORED:
            return PolicyDecision(PolicyAction.DROP, admission.reason, role)
        if self.config.mode == "off":
            return PolicyDecision(PolicyAction.DROP, "policy_mode_off", role)

        if admission.verdict == AdmissionVerdict.SUBSCRIBED_THREAD:
            return PolicyDecision(
                PolicyAction.DIRECT_TO_WORKER,
                "active_subscription",
                role,
                would_accept=True,
                ticket_id=admission.subscribed_ticket_id,
            )
        if admission.verdict == AdmissionVerdict.EXPLICIT_COMMAND:
            return self._evaluate_command(admission.command, role)
        if admission.verdict == AdmissionVerdict.INFERRED_CANDIDATE:
            if self.config.mode == "observe":
                return PolicyDecision(PolicyAction.OBSERVE_LOG, "observe_mode_dry_run", role, would_accept=True)
            if self.config.mode == "auto":
                return PolicyDecision(
                    PolicyAction.ROUTE_TO_COORDINATOR, "auto_proactive_accepted", role, would_accept=True
                )
        return PolicyDecision(PolicyAction.DROP, "unsupported_admission", role)

    def _evaluate_command(self, command: str | None, role: ActorRole) -> PolicyDecision:
        match command:
            case "/fix":
                restricted = self.config.require_maintainer_for_fix
            case "/issue":
                restricted = self.config.require_maintainer_for_issue
            case "/approve" | "/reject" | "/cancel":
                restricted = self.config.require_maintainer_for_approve
            case _:
                if not self.config.allow_member_qa and role == ActorRole.MEMBER:
                    return PolicyDecision(
                        PolicyAction.DENY,
                        "member_qa_disabled",
                        role,
                        reply_message="[Keeper] 当前仅允许维护者和贡献者提问或查询状态。",
                    )
                restricted = False

        if restricted and role not in (ActorRole.MAINTAINER, ActorRole.SYSTEM):
            return PolicyDecision(
                PolicyAction.DENY,
                "maintainer_required",
                role,
                reply_message=f"[Keeper] 执行 {command} 需要维护者权限，请联系项目维护者。",
            )
        return PolicyDecision(PolicyAction.ROUTE_TO_COORDINATOR, "explicit_command_accepted", role, would_accept=True)
