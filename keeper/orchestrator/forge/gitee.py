"""Gitee Webhook 与 API v5 适配器。"""

from __future__ import annotations

import base64
import hashlib
import hmac
from collections.abc import Mapping, Sequence
from typing import Any

from ..models import EventKind, TriggerEvent
from .base import ForgeIssueRef, ForgeRestClient, as_object, header, login, repo_path, text, web_url, webhook_event


class GiteeForgeAdapter(ForgeRestClient):
    provider_name = "gitee"
    default_api_base = "https://gitee.com/api/v5"

    def verify_webhook(self, headers: Mapping[str, str], raw_body: bytes, secret: str) -> bool:
        if not secret:
            return False
        token = header(headers, "x-gitee-token").encode()
        timestamp = header(headers, "x-gitee-timestamp")
        expected = secret.encode()
        if timestamp:
            message = f"{timestamp}\n{secret}".encode()
            expected = base64.b64encode(hmac.new(secret.encode(), message, hashlib.sha256).digest())
        return hmac.compare_digest(token, expected)

    def parse_webhook(self, headers: Mapping[str, str], payload: dict[str, Any]) -> TriggerEvent | None:
        name = header(headers, "x-gitee-event").lower()
        project = as_object(payload.get("repository")) or as_object(payload.get("project"))
        repo = text(project.get("full_name") or project.get("path_with_namespace"))
        action = text(payload.get("action")).lower()
        attrs = as_object(payload.get("object_attributes"))
        issue = as_object(payload.get("issue"))
        pr = as_object(payload.get("pull_request")) or as_object(payload.get("merge_request"))
        note = payload.get("comment") or payload.get("note")
        comment = as_object(note)
        is_comment = False
        match name:
            case "issue hook" if action == "open":
                kind = EventKind.ISSUE_OPENED
                subject = entity = issue or attrs
            case "note hook":
                is_comment = True
                entity = comment or attrs
                note_type = text(payload.get("noteable_type") or entity.get("noteable_type")).lower()
                if note_type == "issue":
                    subject, kind = issue, EventKind.ISSUE_COMMENTED
                elif note_type in ("pullrequest", "mergerequest"):
                    subject, kind = pr, EventKind.PR_COMMENTED
                else:
                    return None
            case "merge request hook" | "pull request hook":
                subject = pr or attrs
                status = text(payload.get("status") or subject.get("status")).lower()
                if note or action in ("comment", "commented", "note"):
                    is_comment = True
                    kind, entity = EventKind.PR_COMMENTED, comment
                elif status in ("failed", "failure") or action == "failed":
                    kind, entity = EventKind.CI_FAILED, subject
                elif action in ("open", "reopen"):
                    kind, entity = EventKind.PR_COMMENTED, subject
                else:
                    return None
            case "pipeline hook":
                entity = as_object(payload.get("pipeline")) or attrs or payload
                if text(entity.get("status") or payload.get("status")).lower() != "failed":
                    return None
                kind = EventKind.CI_FAILED
            case _:
                return None

        if kind == EventKind.CI_FAILED:
            target = entity.get("ref") or payload.get("ref") or entity.get("source_branch")
            target = target or as_object(entity.get("head")).get("ref")
            if not target and entity.get("number"):
                target = f"pr-{entity['number']}"
            title = text(entity.get("name") or entity.get("title"))
            details = text(entity.get("logs") or entity.get("log") or entity.get("message") or payload.get("log"))
            body = f"CI failed\n{details or web_url(entity)}"
        else:
            target = subject.get("number") or subject.get("iid") or payload.get("number") or entity.get("noteable_id")
            title = text(subject.get("title"))
            body = text(entity.get("body") or entity.get("note") or entity.get("description"))
            if is_comment:
                body = body or text(note)
                if not body:
                    return None

        # 重新打开 PR 的操作者可能不是正文作者，按实际作者判断命令权限。
        author = login(entity.get("user")) or login(entity.get("author"))
        actor = login(payload.get("sender")) or login(payload.get("user"))
        if kind != EventKind.CI_FAILED and author:
            actor = author
        return webhook_event(
            provider=self.provider_name,
            delivery=header(headers, "x-gitee-event-uuid"),
            event_name=name,
            repo=repo,
            kind=kind,
            target=target,
            entity=entity,
            actor=actor,
            title=title,
            body=body,
        )

    async def create_issue(self, repo: str, title: str, body: str, labels: Sequence[str] = ()) -> ForgeIssueRef:
        # Gitee 的新建 Issue 端点只在路径中接受 owner，仓库名随请求体发送。
        owner_path = repo_path(repo).rsplit("/", 1)[0]
        data = await self._request(
            "POST",
            f"{owner_path}/issues",
            {"repo": repo.split("/")[1], "title": title, "body": body, "labels": ",".join(labels)},
        )
        return ForgeIssueRef(repo, data["number"], web_url(data))
