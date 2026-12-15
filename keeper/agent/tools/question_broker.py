"""通过注入的发送回调发出 ask_user 问题，按会话 ID 或请求 ID 接收回答。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from loguru import logger

SendFrame = Callable[[dict[str, Any]], Awaitable[None]]


@dataclass
class _PendingQuestion:
    future: asyncio.Future[str]
    request_id: str
    default: str


class QuestionBroker:
    """每个会话同时只等待一个回答。关闭时调用 ``cancel_all()`` 释放等待中的工具。"""

    def __init__(self, send_frame: SendFrame) -> None:
        self._send_frame = send_frame
        self._pending: dict[str, _PendingQuestion] = {}
        # 建立 request_id -> conversation_id 反向索引，使 :meth:`reply` 能接受任一句柄。
        self._by_request: dict[str, str] = {}

    async def await_question(
        self,
        conversation_id: str,
        *,
        prompt: str,
        choices: list[str] | None = None,
        default: str = "",
        timeout_s: float = 600.0,
    ) -> str:
        """发出 ``clarify.request`` 并等待回答。

        发送失败、超时或新问题替换旧问题时返回默认值。调用方取消任务时继续传播取消。
        """
        existing = self._pending.get(conversation_id)
        if existing is not None:
            logger.error(
                "question_broker: overlapping question for conversation {}; fail-safing the stale one",
                conversation_id,
            )
            self._by_request.pop(existing.request_id, None)
            if not existing.future.done():
                existing.future.set_result(existing.default)

        request_id = uuid4().hex
        loop = asyncio.get_running_loop()
        future: asyncio.Future[str] = loop.create_future()
        self._pending[conversation_id] = _PendingQuestion(future=future, request_id=request_id, default=default)
        self._by_request[request_id] = conversation_id
        try:
            await self._send_frame(
                {
                    "jsonrpc": "2.0",
                    "method": "clarify.request",
                    "params": {
                        "conversation_id": conversation_id,
                        "request_id": request_id,
                        "question": prompt,
                        "choices": choices or [],
                    },
                }
            )
            return await asyncio.wait_for(future, timeout_s)
        except asyncio.TimeoutError:
            return default
        except Exception:  # noqa: BLE001 — 失效保护：循环必须得到字符串
            logger.exception("question_broker: await_question failed for {}", conversation_id)
            return default
        finally:
            # 只撤回当前请求自己的记录；重叠问题可能已在同一 conversation_id 下替换了它。
            current = self._pending.get(conversation_id)
            if current is not None and current.request_id == request_id:
                self._pending.pop(conversation_id, None)
            self._by_request.pop(request_id, None)

    def pending_req(self, conversation_id: str) -> str | None:
        """查询会话中正在等待回答的请求 ID。"""
        pending = self._pending.get(conversation_id)
        return pending.request_id if pending is not None else None

    def reply(self, key: str, answer: str) -> bool:
        """按会话 ID 或请求 ID 接收回答。未匹配、超时或重复回答时返回 False。"""
        conversation_id = key if key in self._pending else self._by_request.get(key)
        if conversation_id is None:
            return False
        pending = self._pending.get(conversation_id)
        if pending is None or pending.future.done():
            return False
        pending.future.set_result(answer)
        return True

    def cancel_all(self) -> None:
        """用各自的默认值结束所有等待，索引由 ``await_question`` 清理。"""
        for pending in self._pending.values():
            if not pending.future.done():
                pending.future.set_result(pending.default)


__all__ = ["QuestionBroker", "SendFrame"]
