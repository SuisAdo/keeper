"""GitHub Webhook 与 REST 适配器。"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping, Sequence
from typing import Any

from ..models import ActorRole, EventKind, TriggerEvent
from .base import ForgeIssueRef, ForgeRestClient, as_object, header, login, repo_path, text, web_url, webhook_event


class GitHubForgeAdapter(ForgeRestClient):
    provider_name = "github"
    default_api_base = "https://api.github.com"

    def verify_webhook(self, headers: Mapping[str, str], raw_body: bytes, secret: str) -> bool:
        if not secret:
            return False
        signature = header(headers, "x-hub-signature-256")
        digest = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature.encode(), f"sha256={digest}".encode())

    def parse_webhook(self, headers: Mapping[str, str], payload: dict[str, Any]) -> TriggerEvent | None:
        name = header(headers, "x-github-event").lower()
        repo = text(as_object(payload.get("repository")).get("full_name"))
        issue = as_object(payload.get("issue"))
        role = ActorRole.MEMBER
        match name, payload.get("action"):
            case "issues", "opened":
                kind = EventKind.ISSUE_OPENED
                entity = issue
            case "issue_comment", "created":
                kind = EventKind.PR_COMMENTED if "pull_request" in issue else EventKind.ISSUE_COMMENTED
                entity = as_object(payload.get("comment"))
            case "workflow_run", "completed":
                kind = EventKind.CI_FAILED
                entity = as_object(payload.get("workflow_run"))
                if entity.get("conclusion") not in ("failure", "timed_out"):
                    return None
            case _:
                return None

        if not entity:
            return None
        if kind == EventKind.CI_FAILED:
            target = entity.get("head_branch")
            title = text(entity.get("name") or entity.get("display_title"))
            details = text(entity.get("logs") or entity.get("log") or entity.get("message")) or web_url(entity)
            # 日志的首行即使看起来像控制命令，也只是构建输出。
            body = f"CI {entity['conclusion']}\n{details}"
        else:
            target = issue.get("number")
            title = text(issue.get("title"))
            body = text(entity.get("body"))
            # 评论只能使用评论者自己的关联，不能继承 Issue 作者的维护者权限。
            association = entity.get("author_association", payload.get("author_association"))
            if association in ("OWNER", "MEMBER", "COLLABORATOR"):
                role = ActorRole.MAINTAINER

        return webhook_event(
            provider=self.provider_name,
            delivery=header(headers, "x-github-delivery"),
            event_name=name,
            repo=repo,
            kind=kind,
            target=target,
            entity=entity,
            actor=login(entity.get("user")) or login(payload.get("sender")) or login(entity.get("actor")),
            role=role,
            title=title,
            body=body,
        )

    async def create_issue(self, repo: str, title: str, body: str, labels: Sequence[str] = ()) -> ForgeIssueRef:
        data = await self._request(
            "POST", f"{repo_path(repo)}/issues", {"title": title, "body": body, "labels": list(labels)}
        )
        return ForgeIssueRef(repo, data["number"], web_url(data))
