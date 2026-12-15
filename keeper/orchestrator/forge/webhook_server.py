"""单请求、固定长度的 HTTP/1.1 Webhook 入口。"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from loguru import logger

from keeper.config.keeper import OrchestratorWebhookConfig

from ..pipeline import EventBus
from .base import ForgeAdapter
from .gitee import GiteeForgeAdapter
from .github import GitHubForgeAdapter

_REASONS = {
    200: "OK",
    202: "Accepted",
    400: "Bad Request",
    401: "Unauthorized",
    404: "Not Found",
    408: "Request Timeout",
    413: "Payload Too Large",
    500: "Internal Server Error",
}
_Response = tuple[int, dict[str, Any]]
_StatsProvider = Callable[[], dict[str, Any] | Awaitable[dict[str, Any]]]


def _parse_headers(raw: bytes) -> tuple[str, str, dict[str, str], int]:
    request_line, *lines = raw[:-4].decode("latin-1").split("\r\n")
    method, path, version = request_line.split(" ")
    if version != "HTTP/1.1" or not path.startswith("/"):
        raise ValueError("Invalid request line")
    headers = {}
    for line in lines:
        name, sep, value = line.partition(":")
        name = name.lower()
        if not sep or not re.fullmatch(r"[a-z0-9!#$%&'*+.^_|~-]+", name) or name in headers:
            raise ValueError("Invalid or repeated header")
        headers[name] = value.strip(" \t")
    length = headers.get("content-length", "0")
    if "transfer-encoding" in headers or not re.fullmatch("[0-9]+", length):
        raise ValueError("Expected a fixed Content-Length")
    return method, path.partition("?")[0], headers, int(length)


class WebhookIngressServer:
    """显式 start/stop。配置来自 OrchestratorWebhookConfig，也可独立传入监听参数。"""

    def __init__(
        self,
        bus: EventBus,
        config: OrchestratorWebhookConfig | None = None,
        *,
        host: str | None = None,
        port: int | None = None,
        max_body_bytes: int | None = None,
        gitee_secret: str | None = None,
        github_secret: str | None = None,
        adapters: Mapping[str, ForgeAdapter] | None = None,
        stats_provider: _StatsProvider | None = None,
    ) -> None:
        config = config or OrchestratorWebhookConfig()
        self._host = config.host if host is None else host
        self._port = config.port if port is None else port
        self._max_body_bytes = config.max_body_bytes if max_body_bytes is None else max_body_bytes
        self._bus = bus
        self._stats_provider = stats_provider
        self._adapters = (
            adapters if adapters is not None else {"gitee": GiteeForgeAdapter(), "github": GitHubForgeAdapter()}
        )
        self._secrets = {
            "gitee": config.gitee_secret if gitee_secret is None else gitee_secret,
            "github": config.github_secret if github_secret is None else github_secret,
        }
        self._server: asyncio.Server | None = None
        self._connections: set[asyncio.StreamWriter] = set()
        self._handlers: set[asyncio.Task[None]] = set()

    @property
    def bound_port(self) -> int | None:
        if self._server and self._server.sockets:
            return self._server.sockets[0].getsockname()[1]
        return None

    async def start(self) -> None:
        if self._server is None:
            self._server = await asyncio.start_server(self._handle, self._host, self._port)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            for writer in self._connections:
                writer.close()
            # 关闭连接不会中断已经进入 EventBus 的请求。关闭状态库前先等待它们退出。
            handlers = tuple(self._handlers)
            for task in handlers:
                task.cancel()
            await asyncio.gather(*handlers, return_exceptions=True)
            await self._server.wait_closed()
            self._server = None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._handlers.add(task)
        self._connections.add(writer)
        try:
            try:
                status, payload = await self._request(reader)
                body = json.dumps(payload, ensure_ascii=False).encode()
            except Exception as exc:
                # 不记录请求数据、签名或可能包含令牌的异常详情。
                logger.error("Webhook request failed ({})", type(exc).__name__)
                status, body = 500, b'{"status":"error"}'
            writer.write(
                f"HTTP/1.1 {status} {_REASONS[status]}\r\n"
                f"Content-Type: application/json; charset=utf-8\r\n"
                f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                + body
            )
            await writer.drain()
        except ConnectionError:
            pass
        finally:
            if task is not None:
                self._handlers.discard(task)
            self._connections.discard(writer)
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass

    async def _request(self, reader: asyncio.StreamReader) -> _Response:
        try:
            async with asyncio.timeout(10):
                method, path, headers, length = _parse_headers(await reader.readuntil(b"\r\n\r\n"))
                if length > self._max_body_bytes:
                    return 413, {"status": "too_large"}
                if (method, path) == ("GET", "/health"):
                    return await self._health()
                provider = path.removeprefix("/webhooks/")
                if method != "POST" or provider not in self._secrets or provider not in self._adapters:
                    return 404, {"status": "not_found"}
                raw_body = await reader.readexactly(length)
        except (ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            return 400, {"status": "bad_request"}
        except TimeoutError:
            return 408, {"status": "timeout"}

        adapter = self._adapters[provider]
        if not adapter.verify_webhook(headers, raw_body, self._secrets[provider]):
            return 401, {"status": "unauthorized"}
        try:
            payload = json.loads(raw_body)
        except (ValueError, RecursionError):
            return 400, {"status": "invalid_json"}
        if not isinstance(payload, dict):
            return 400, {"status": "invalid_json"}
        event = adapter.parse_webhook(headers, payload)
        if event is None:
            return 202, {"status": "ignored"}
        outcome = await self._bus.publish(event)
        return 202, {
            "event_id": outcome.event_id,
            "processing_status": outcome.processing_status,
            "duplicate": outcome.duplicate,
        }

    async def _health(self) -> _Response:
        snapshot: dict[str, Any] = {"status": "ok"}
        if self._stats_provider is not None:
            stats = await asyncio.to_thread(self._stats_provider)
            snapshot["stats"] = await stats if isinstance(stats, Awaitable) else stats
        return 200, snapshot
