"""Forge REST 与 Webhook 入口。"""

from .base import ForgeAdapter, ForgeIssue, ForgeIssueRef, ForgePRRef
from .gitee import GiteeForgeAdapter
from .github import GitHubForgeAdapter
from .webhook_server import WebhookIngressServer

__all__ = [
    "ForgeAdapter",
    "ForgeIssue",
    "ForgeIssueRef",
    "ForgePRRef",
    "GiteeForgeAdapter",
    "GitHubForgeAdapter",
    "WebhookIngressServer",
]
