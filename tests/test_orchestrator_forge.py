"""离线验证 Forge 契约，并通过本机 TCP 连接验证 Webhook 全链路。"""

from __future__ import annotations

import asyncio
import base64
import hmac
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from keeper.config.keeper import OrchestratorPolicyConfig, OrchestratorWebhookConfig
from keeper.orchestrator import (
    ActorRole,
    EventAdmissionFilter,
    EventBus,
    EventKind,
    EventSourceKind,
    ForgeIssue,
    ForgeIssueRef,
    ForgePRRef,
    GiteeForgeAdapter,
    GitHubForgeAdapter,
    OrchestratorPolicyGate,
    OrchestratorStore,
    WebhookIngressServer,
    format_untrusted_event_prompt,
)

_REPO = "team/demo"
_BASE = {"repository": {"full_name": _REPO}, "sender": {"login": "dev"}}
_GITEE = {**_BASE, "action": "open", "issue": {"id": 12, "number": "I2X", "title": "错误", "body": "详情"}}
_GITHUB = {**_BASE, "action": "opened", "issue": {"id": 12, "number": 3, "title": "错误", "body": "详情"}}


def _github_signature(body: bytes) -> str:
    return "sha256=" + hmac.digest(b"github-secret", body, "sha256").hex()


def test_gitee_token_and_timestamp():
    adapter = GiteeForgeAdapter()
    secret = "gitee-secret"
    stamp = "1700000000000"
    token = base64.b64encode(hmac.digest(secret.encode(), f"{stamp}\n{secret}".encode(), "sha256")).decode()
    plain = {"X-Gitee-Token": secret}
    signed = {"x-gITee-token": token, "X-Gitee-Timestamp": stamp}
    assert adapter.verify_webhook(plain, b"{}", secret)
    assert adapter.verify_webhook(signed, b"{}", secret)
    assert not adapter.verify_webhook(plain, b"{}", "wrong")
    assert not adapter.verify_webhook(signed, b"{}", "wrong")
    assert not adapter.verify_webhook({**signed, "X-Gitee-Timestamp": "1"}, b"{}", secret)
    assert not adapter.verify_webhook({"X-Gitee-Token": token}, b"{}", secret)
    assert not adapter.verify_webhook({**plain, "X-Gitee-Timestamp": stamp}, b"{}", secret)
    assert not adapter.verify_webhook({}, b"{}", secret)
    assert not adapter.verify_webhook({"X-Gitee-Token": ""}, b"{}", "")


def test_github_verifies_exact_bytes_and_algorithm():
    adapter = GitHubForgeAdapter()
    raw = '{"title": "故障"}\n'.encode()
    signature = _github_signature(raw)
    headers = {"X-HuB-Signature-256": signature}
    assert adapter.verify_webhook(headers, raw, "github-secret")
    assert not adapter.verify_webhook(headers, raw.strip(), "github-secret")
    assert not adapter.verify_webhook(headers, raw, "other")
    empty_key_signature = "sha256=" + hmac.digest(b"", raw, "sha256").hex()
    assert not adapter.verify_webhook({"X-Hub-Signature-256": empty_key_signature}, raw, "")
    assert not adapter.verify_webhook({}, raw, "github-secret")
    for invalid in (signature[7:], "sha1=" + signature[7:], "sha256=é", ""):
        assert not adapter.verify_webhook({"x-hub-signature-256": invalid}, raw, "github-secret")


def test_gitee_open_issue_maps_sender_and_prefers_delivery_id():
    adapter = GiteeForgeAdapter()
    headers = {"X-GITEE-event": "Issue Hook", "x-gitee-event-uuid": "delivery-1"}
    payload = {**_GITEE, "password": "sensitive", "mentioned_bot": True}
    event = adapter.parse_webhook(headers, payload)
    assert event.source_kind == EventSourceKind.FORGE_WEBHOOK
    assert (event.channel, event.event_kind, event.actor_id) == ("gitee", EventKind.ISSUE_OPENED, "dev")
    assert event.thread_key == "gitee:team/demo#issue:I2X"
    assert (event.title, event.raw_text) == ("错误", "详情")
    assert event.idempotency_key == "gitee:delivery-1"
    assert event.event_id == adapter.parse_webhook(headers, payload).event_id
    assert event.payload["repo"] == _REPO and "password" not in event.payload and "mentioned_bot" not in event.payload


@pytest.mark.parametrize(
    ("note_type", "field", "kind", "topic"),
    [
        ("Issue", "issue", EventKind.ISSUE_COMMENTED, "issue"),
        ("PullRequest", "pull_request", EventKind.PR_COMMENTED, "pr"),
    ],
)
def test_gitee_comment_uses_comment_body_and_identity(note_type, field, kind, topic):
    adapter = GiteeForgeAdapter()
    headers = {"x-gitee-event": "Note Hook"}
    comment = {"id": 55, "updated_at": "t1", "body": "/fix please", "user": {"login": "bot"}}
    payload = {
        "project": {"path_with_namespace": _REPO},
        "noteable_type": note_type,
        field: {"number": 2, "title": "title", "body": "parent", "user": {"login": "someone"}},
        "comment": comment,
    }
    event = adapter.parse_webhook(headers, payload)
    assert event.event_kind == kind
    assert event.thread_key == f"gitee:team/demo#{topic}:2"
    assert (event.actor_id, event.title, event.raw_text) == ("bot", "title", "/fix please")
    assert event.idempotency_key == "gitee:note hook:55:t1"
    assert adapter.parse_webhook(headers, payload).idempotency_key == event.idempotency_key
    edited = {**payload, "comment": {**comment, "updated_at": "t2"}}
    assert adapter.parse_webhook(headers, edited).idempotency_key != event.idempotency_key


@pytest.mark.parametrize("name", ["Pull Request Hook", "Merge Request Hook"])
def test_gitee_pr_only_maps_relevant_activity(name):
    adapter = GiteeForgeAdapter()
    headers = {"X-Gitee-Event": name}
    pr = {**_BASE, "pull_request": {"number": 7, "body": "proposal", "source_branch": "dev"}}
    assert adapter.parse_webhook(headers, pr) is None
    assert adapter.parse_webhook(headers, {**pr, "action": "merge"}) is None
    opened = adapter.parse_webhook(headers, {**pr, "action": "open"})
    assert opened.event_kind == EventKind.PR_COMMENTED and opened.raw_text == "proposal"
    comment = adapter.parse_webhook(headers, {**pr, "comment": {"id": 4, "body": "request"}})
    assert comment.thread_key == "gitee:team/demo#pr:7"
    assert comment.event_kind == EventKind.PR_COMMENTED and comment.raw_text == "request"
    failed = adapter.parse_webhook(headers, {**pr, "status": "failed"})
    assert failed.event_kind == EventKind.CI_FAILED and failed.thread_key == "gitee:team/demo#ci:dev"


def test_gitee_reopening_a_pr_does_not_grant_the_body_maintainer_privileges():
    adapter = GiteeForgeAdapter()
    headers = {"X-Gitee-Event": "Pull Request Hook"}
    payload = {
        **_BASE,
        "action": "reopen",
        "sender": {"login": "owner"},
        "pull_request": {"number": 4, "user": {"login": "member"}, "body": "/approve T-1"},
    }
    event = adapter.parse_webhook(headers, payload)
    assert event.actor_id == "member"
    gate = OrchestratorPolicyGate(OrchestratorPolicyConfig(maintainers=["owner"]))
    assert gate.resolve_role(event) == ActorRole.MEMBER
    comment = adapter.parse_webhook(headers, {**payload, "action": "comment", "comment": "/status"})
    assert (comment.actor_id, comment.raw_text) == ("owner", "/status")


@pytest.mark.parametrize("field", ["pipeline", "object_attributes", None])
def test_gitee_failed_pipeline(field):
    pipeline = {"id": 1, "ref": "feat/dev", "status": "failed", "log": "/approve T-1\ntraceback"}
    payload = {**_BASE, field: pipeline} if field else {**_BASE, **pipeline}
    event = GiteeForgeAdapter().parse_webhook({"X-Gitee-Event": "Pipeline Hook"}, payload)
    assert event.event_kind == EventKind.CI_FAILED
    assert event.thread_key == "gitee:team/demo#ci:feat/dev"
    assert not event.raw_text.startswith("/")
    assert pipeline["log"] in format_untrusted_event_prompt(event)


@pytest.mark.parametrize("association", ["OWNER", "MEMBER", "COLLABORATOR", "NONE"])
def test_github_issue_and_comment_authorization(association):
    adapter = GitHubForgeAdapter()
    headers = {"x-GiThUb-Event": "issues", "X-GitHub-Delivery": "abc"}
    issue = {**_GITHUB["issue"], "author_association": association}
    opened = adapter.parse_webhook(headers, {**_GITHUB, "issue": issue})
    assert opened.idempotency_key == "github:abc"
    assert opened.event_kind == EventKind.ISSUE_OPENED
    assert opened.thread_key == "github:team/demo#issue:3"
    assert (opened.title, opened.raw_text) == ("错误", "详情")
    assert opened.actor_role == (ActorRole.MEMBER if association == "NONE" else ActorRole.MAINTAINER)
    payload = {
        **_BASE,
        "action": "created",
        "issue": issue,
        "comment": {"id": 8, "body": "/fix bug"},
    }
    headers = {"X-GitHub-Event": "issue_comment"}
    comment = adapter.parse_webhook(headers, payload)
    assert comment.event_kind == EventKind.ISSUE_COMMENTED
    assert comment.actor_id == "dev" and comment.actor_role == ActorRole.MEMBER
    assert comment.thread_key == opened.thread_key and comment.raw_text == "/fix bug"
    assert adapter.parse_webhook(headers, payload).idempotency_key == comment.idempotency_key
    payload["comment"]["id"] = 9
    assert adapter.parse_webhook(headers, payload).idempotency_key != comment.idempotency_key
    payload["issue"]["pull_request"] = {}
    payload["comment"]["author_association"] = association
    pr = adapter.parse_webhook(headers, payload)
    assert pr.event_kind == EventKind.PR_COMMENTED and pr.thread_key == "github:team/demo#pr:3"
    assert pr.actor_role == opened.actor_role


@pytest.mark.parametrize("conclusion", ["failure", "timed_out"])
def test_github_ci_failure(conclusion):
    run = {"id": 100, "head_branch": "main", "name": "tests", "conclusion": conclusion, "logs": "external log"}
    event = GitHubForgeAdapter().parse_webhook(
        {"X-GitHub-Event": "workflow_run"}, {**_BASE, "action": "completed", "workflow_run": run}
    )
    assert event.event_kind == EventKind.CI_FAILED
    assert event.thread_key == "github:team/demo#ci:main"
    assert event.title == "tests"
    assert "external log\n[END UNTRUSTED" in format_untrusted_event_prompt(event)


@pytest.mark.parametrize(
    ("provider", "name", "payload"),
    [
        ("gitee", "Issue Hook", {**_GITEE, "action": "close"}),
        ("gitee", "Note Hook", {**_GITEE, "noteable_type": "Commit"}),
        ("gitee", "Pipeline Hook", {**_BASE, "status": "success", "ref": "main"}),
        ("gitee", "Push Hook", _GITEE),
        ("github", "issues", {**_GITHUB, "action": "closed"}),
        ("github", "issue_comment", {**_GITHUB, "action": "edited", "comment": {"body": "edit"}}),
        ("github", "workflow_run", {**_BASE, "action": "completed", "workflow_run": {"conclusion": "success"}}),
        ("github", "workflow_run", {**_BASE, "action": "requested", "workflow_run": {"conclusion": "failure"}}),
        ("github", "push", _GITHUB),
        ("github", "issues", {**_GITHUB, "repository": None}),
        ("github", "issues", {**_GITHUB, "issue": {"title": "missing number"}}),
    ],
)
def test_irrelevant_and_incomplete_events_are_ignored(provider, name, payload):
    adapter = GiteeForgeAdapter() if provider == "gitee" else GitHubForgeAdapter()
    assert adapter.parse_webhook({f"x-{provider}-event": name}, payload) is None


@pytest.mark.parametrize(
    ("adapter_type", "api", "number", "issue_path", "labels"),
    [
        (GiteeForgeAdapter, "https://gitee.com/api/v5", "IA3", "/repos/team/issues", "bug,ui"),
        (GitHubForgeAdapter, "https://api.github.com", 3, "/repos/team/demo/issues", ["bug", "ui"]),
    ],
)
async def test_rest_api_with_injected_client(adapter_type, api, number, issue_path, labels):
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.headers["Authorization"] == "Bearer api-token"
        assert "api-token" not in str(request.url)
        if request.method == "GET":
            assert str(request.url) == f"{api}/repos/team/demo/issues/{number}"
            return httpx.Response(
                200,
                json={
                    "number": number,
                    "title": "Bug",
                    "body": "details",
                    "labels": [{"name": "bug"}, "ui"],
                    "html_url": "https://example.com/issue",
                    "state": "open",
                },
            )
        assert request.method == "POST"
        data = json.loads(request.content)
        if request.url.path.endswith("/issues"):
            assert str(request.url) == api + issue_path
            expected = {"title": "Bug", "body": "details", "labels": labels}
            if adapter_type is GiteeForgeAdapter:
                expected["repo"] = "demo"
            assert data == expected
            return httpx.Response(201, json={"number": number, "html_url": "https://example.com/issue"})
        assert str(request.url) == f"{api}/repos/team/demo/pulls"
        assert data == {"title": "Fix", "body": "done", "head": "fix/bug", "base": "main"}
        return httpx.Response(201, json={"number": 11, "html_url": "https://example.com/pr"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        adapter = adapter_type(api_token="api-token", client=client)
        issue = await adapter.fetch_issue(_REPO, number)
        assert issue == ForgeIssue(_REPO, number, "https://example.com/issue", "Bug", "details", ("bug", "ui"), "open")
        prompt = issue.format_untrusted_prompt()
        assert prompt.count("[BEGIN UNTRUSTED") == 2 and prompt.count("[END UNTRUSTED") == 2
        ref = await adapter.create_issue(_REPO, "Bug", "details", ("bug", "ui"))
        assert ref == ForgeIssueRef(_REPO, number, issue.url)
        pr = await adapter.create_pull_request(_REPO, "Fix", "done", "fix/bug", "main")
        assert pr == ForgePRRef(_REPO, 11, "https://example.com/pr")
        assert len(requests) == 3 and not client.is_closed


@pytest.mark.parametrize("adapter_type", [GiteeForgeAdapter, GitHubForgeAdapter])
async def test_custom_api_base_transport_and_errors(adapter_type):
    def reject(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://forge.example/api/repos/team/demo/issues/404"
        return httpx.Response(404)

    adapter = adapter_type(api_base="https://forge.example/api/", transport=httpx.MockTransport(reject))
    with pytest.raises(httpx.HTTPStatusError) as exc:
        await adapter.fetch_issue(_REPO, 404)
    assert exc.value.response.status_code == 404
    with pytest.raises(ValueError):
        await adapter.fetch_issue("team/..", 404)


async def test_rest_client_uses_injected_enterprise_base_url():
    def respond(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://enterprise.example/api/v3/repos/team/demo/issues/1"
        return httpx.Response(200, json={"number": 1, "title": "Hello", "body": None})

    async with httpx.AsyncClient(
        base_url="https://enterprise.example/api/v3/", transport=httpx.MockTransport(respond)
    ) as client:
        issue = await GitHubForgeAdapter(client=client).fetch_issue(_REPO, 1)
        assert issue.body == ""


@pytest.fixture
async def ingress(tmp_path):
    policy = OrchestratorPolicyConfig(mode="auto")
    config = OrchestratorWebhookConfig(github_secret="github-secret", gitee_secret="gitee-secret", max_body_bytes=1024)
    with OrchestratorStore(tmp_path / "server.db") as store:
        bus = EventBus(
            store,
            EventAdmissionFilter(policy, store),
            OrchestratorPolicyGate(policy),
            on_route=AsyncMock(return_value=None),
        )
        server = WebhookIngressServer(bus, config, port=0, stats_provider=store.get_summary_stats)
        assert server.bound_port is None
        await server.start()
        port = server.bound_port
        assert port and port > 0
        await server.start()
        assert server.bound_port == port
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                yield client, bus
        finally:
            await server.stop()
            assert server.bound_port is None


async def test_health_routing_auth_and_limits(ingress):
    client, bus = ingress
    health = await client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "stats": bus.store.get_summary_stats()}
    assert (await client.get("/webhooks/github")).status_code == 404
    assert (await client.post("/webhooks/other")).status_code == 404
    assert (await client.post("/webhooks/github", content=b"{")).status_code == 401
    assert (await client.post("/webhooks/gitee", json=_GITEE)).status_code == 401
    headers = {"x-gitEE-token": "gitee-secret"}
    for invalid in (b"{", b"\xff", b"[]"):
        assert (await client.post("/webhooks/gitee", headers=headers, content=invalid)).status_code == 400
    assert (await client.post("/webhooks/gitee", headers=headers, content=b"x" * 1025)).status_code == 413
    ignored = await client.post("/webhooks/gitee", headers=headers, content=b"{}" + b" " * 1022)
    assert ignored.status_code == 202 and ignored.json() == {"status": "ignored"}
    assert bus.store.list_events() == []
    bus.on_route.assert_not_awaited()


@pytest.mark.parametrize("provider", ["github", "gitee"])
async def test_signed_webhooks_and_duplicate_delivery(ingress, provider):
    client, bus = ingress
    if provider == "github":
        raw = json.dumps(_GITHUB, ensure_ascii=False).encode()
        headers = {"X-GitHub-Event": "issues", "x-github-delivery": "id", "x-hub-signature-256": _github_signature(raw)}
        tampered = await client.post("/webhooks/github", headers=headers, content=raw + b" ")
        assert tampered.status_code == 401
    else:
        raw = json.dumps(_GITEE, ensure_ascii=False).encode()
        headers = {"X-Gitee-Event": "Issue Hook", "X-Gitee-Event-UUID": "id", "X-Gitee-Token": "gitee-secret"}
    path = f"/webhooks/{provider}"
    accepted = await client.post(path, headers=headers, content=raw)
    assert accepted.status_code == 202
    (row,) = bus.store.list_events()
    assert row["raw_text"] == "详情"
    assert accepted.json() == {"event_id": row["event_id"], "processing_status": "routed", "duplicate": False}
    duplicate = await client.post(path, headers=headers, content=raw)
    assert duplicate.status_code == 202
    assert duplicate.json() == {"event_id": row["event_id"], "processing_status": "duplicate", "duplicate": True}
    bus.on_route.assert_awaited_once()
    stats = (await client.get("/health")).json()["stats"]
    assert stats["events_total"] == stats["policy_audits_total"] == 1


@pytest.mark.parametrize(
    ("length", "status"),
    [(b"-1", 400), (b"2\r\nContent-Length: 3", 400), (b"2\r\nTransfer-Encoding: chunked", 400), (b"9999", 413)],
)
async def test_rejects_invalid_framing_without_waiting_for_body(ingress, length, status):
    client, bus = ingress
    reader, writer = await asyncio.open_connection("127.0.0.1", client.base_url.port)
    try:
        writer.write(b"POST /webhooks/github HTTP/1.1\r\nHost: localhost\r\nContent-Length: " + length + b"\r\n\r\n")
        await writer.drain()
        response = await asyncio.wait_for(reader.read(), timeout=3)
        assert response.startswith(f"HTTP/1.1 {status} ".encode())
    finally:
        writer.close()
        await writer.wait_closed()
    assert not bus.store.list_events()


async def test_in_flight_delivery_does_not_block_health_or_route_a_retry(ingress):
    client, bus = ingress
    started = asyncio.Event()
    release = asyncio.Event()

    async def wait_for_release(*args):
        started.set()
        await release.wait()

    bus.on_route.side_effect = wait_for_release
    headers = {"X-Gitee-Event": "Issue Hook", "X-Gitee-Token": "gitee-secret"}
    path = "/webhooks/gitee"
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        original = group.create_task(client.post(path, headers=headers, json=_GITEE))
        await started.wait()
        retry = await client.post(path, headers=headers, json=_GITEE)
        assert retry.status_code == 202 and retry.json()["duplicate"]
        assert (await client.get("/health")).json()["stats"]["policy_audits_total"] == 1
        release.set()
    assert original.result().json()["processing_status"] == "routed"
    bus.on_route.assert_awaited_once()


async def test_failed_dispatch_does_not_expose_exception_to_http_client(ingress):
    client, bus = ingress
    bus.on_route.side_effect = RuntimeError("internal details")
    headers = {"X-Gitee-Event": "Issue Hook", "X-Gitee-Token": "gitee-secret"}
    response = await client.post("/webhooks/gitee", headers=headers, json=_GITEE)
    assert response.status_code == 500 and "internal details" not in response.text
    (row,) = bus.store.list_events()
    assert row["processing_status"] == "failed" and row["error"] == "internal details"
