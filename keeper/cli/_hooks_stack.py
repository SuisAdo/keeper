"""Compose caller-provided AgentLoop hooks in registration order."""

from __future__ import annotations

from collections.abc import Iterable

from keeper.agent.hook import AgentHook, CompositeHook


def build_hooks_stack(*, extra_hooks: Iterable[AgentHook] | None = None) -> CompositeHook:
    return CompositeHook(extra_hooks)


__all__ = ["build_hooks_stack"]
