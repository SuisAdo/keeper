"""Forge 协议、REST 公共操作与 Webhook 事件规范化。"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from keeper.security.trust import wrap_untrusted

from ..models import ActorRole, EventKind, EventSourceKind, TriggerEvent


@dataclass(frozen=True)
class ForgeIssueRef:
    repo: str
    number: str | int  # Gitee 的 Issue 编号可以是字母数字串。
    url: str


@dataclass(frozen=True)
class ForgeIssue(ForgeIssueRef):
    title: str
    body: str
    labels: tuple[str, ...] = ()
    state: str = ""

    def format_untrusted_prompt(self) -> str:
        return "\n".join(
            (wrap_untrusted(self.title, source="issue title"), wrap_untrusted(self.body, source="issue body"))
        ).strip()


@dataclass(frozen=True)
class ForgePRRef:
    repo: str
    number: str | int
    url: str


class ForgeAdapter(Protocol):
    provider_name: str

    def verify_webhook(self, headers: Mapping[str, str], raw_body: bytes, secret: str) -> bool: ...

    def parse_webhook(self, headers: Mapping[str, str], payload: dict[str, Any]) -> TriggerEvent | None: ...

    async def fetch_issue(self, repo: str, number: str | int) -> ForgeIssue: ...

    async def create_issue(self, repo: str, title: str, body: str, labels: Sequence[str] = ()) -> ForgeIssueRef: ...

    async def create_pull_request(self, repo: str, title: str, body: str, head: str, base: str) -> ForgePRRef: ...


def header(headers: Mapping[str, str], name: str) -> str:
    return next((value for key, value in headers.items() if key.lower() == name), "")


def as_object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def login(user: Any) -> str:
    user = as_object(user)
    return text(user.get("login")) or text(user.get("username")) or str(user.get("id") or "")


def web_url(data: dict[str, Any]) -> str:
    return text(data.get("html_url") or data.get("web_url") or data.get("url"))


def webhook_event(
    *,
    provider: str,
    delivery: str,
    event_name: str,
    repo: str,
    kind: EventKind,
    target: str | int | None,
    entity: dict[str, Any],
    actor: str,
    title: str,
    body: str,
    role: ActorRole = ActorRole.MEMBER,
) -> TriggerEvent | None:
    """只保存业务字段，避免把签名、密码和原始嵌套对象带进收件箱。"""
    if not repo.strip() or type(target) not in (str, int) or not str(target).strip():
        return None
    match kind:
        case EventKind.CI_FAILED:
            topic = "ci"
        case EventKind.PR_COMMENTED:
            topic = "pr"
        case _:
            topic = "issue"
    thread_key = f"{provider}:{repo}#{topic}:{target}"
    entity_id = entity.get("id")
    updated = entity.get("updated_at") or entity.get("created_at")
    if delivery:
        key = f"{provider}:{delivery}"
    elif entity_id and updated:
        key = f"{provider}:{event_name}:{entity_id}:{updated}"
    else:
        # 缺少投递 ID/时间时，以稳定内容区分同一线程的不同评论或构建。
        data = json.dumps([thread_key, entity, actor, title, body], sort_keys=True, separators=(",", ":"))
        key = f"{provider}:{event_name}:{hashlib.sha256(data.encode()).hexdigest()}"

    return TriggerEvent(
        event_id=uuid.uuid5(uuid.NAMESPACE_URL, key).hex,
        idempotency_key=key,
        source_kind=EventSourceKind.FORGE_WEBHOOK,
        event_kind=kind,
        channel=provider,
        chat_id=repo,
        thread_key=thread_key,
        actor_id=actor,
        actor_role=role,
        title=title,
        raw_text=body,
        message_id=str(entity_id) if entity_id else None,
        payload={
            "provider": provider,
            "repo": repo,
            "ref" if topic == "ci" else "number": target,
            "url": web_url(entity),
        },
    )


def _segment(value: str | int) -> str:
    if not value or value in (".", "..") or "/" in str(value):
        raise ValueError("Invalid Forge path segment")
    return quote(str(value), safe="")


def repo_path(repo: str) -> str:
    owner, name = repo.split("/")
    return f"/repos/{_segment(owner)}/{_segment(name)}"


class ForgeRestClient:
    """可注入长期复用的 AsyncClient，生命周期由调用者管理。"""

    default_api_base: str

    def __init__(
        self,
        api_token: str = "",
        api_base: str = "",
        *,
        client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if client is not None and transport is not None:
            raise ValueError("Specify either client or transport")
        self._client = client
        self._transport = transport
        client_base = str(client.base_url) if client is not None and client.base_url.is_absolute_url else ""
        self._api_base = (api_base or client_base or self.default_api_base).rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_token}"} if api_token else {}

    async def _request(self, method: str, path: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        url = self._api_base + path
        if self._client is not None:
            response = await self._client.request(method, url, json=data, headers=self._headers)
        else:
            async with httpx.AsyncClient(transport=self._transport) as client:
                response = await client.request(method, url, json=data, headers=self._headers)
        response.raise_for_status()
        return response.json()

    async def fetch_issue(self, repo: str, number: str | int) -> ForgeIssue:
        data = await self._request("GET", f"{repo_path(repo)}/issues/{_segment(number)}")
        labels = tuple(label["name"] if isinstance(label, dict) else label for label in data.get("labels") or ())
        return ForgeIssue(
            repo=repo,
            number=data.get("number", number),
            url=web_url(data),
            title=text(data.get("title")),
            body=text(data.get("body")),
            labels=labels,
            state=text(data.get("state")),
        )

    async def create_pull_request(self, repo: str, title: str, body: str, head: str, base: str) -> ForgePRRef:
        data = await self._request(
            "POST", f"{repo_path(repo)}/pulls", {"title": title, "body": body, "head": head, "base": base}
        )
        return ForgePRRef(repo, data["number"], web_url(data))
