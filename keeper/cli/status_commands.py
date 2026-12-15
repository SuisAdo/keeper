"""System configuration summary for the unified ``keeper status`` command."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rich.console import Console

from keeper import __logo__
from keeper.cli._plugin_stack import inspect_memory_backend
from keeper.config.loader import get_config_path
from keeper.config.paths import RuntimePaths, resolve_foreground_paths
from keeper.providers.registry import PROVIDERS

if TYPE_CHECKING:
    from keeper.config.keeper import KeeperConfig


def system_summary(config: KeeperConfig, paths: RuntimePaths) -> dict[str, Any]:
    """Summarize the active service configuration without exposing provider credentials."""
    memory = inspect_memory_backend(config)
    memory_status = memory.state
    if memory.state == "available":
        memory_status = f"{memory.backend} ({memory.plugin_id} {memory.plugin_version})"
    elif memory.state == "error":
        memory_status = f"{memory.backend} unavailable ({memory.error})"

    providers = {}
    for spec in PROVIDERS:
        provider = getattr(config.base.providers, spec.name, None)
        if provider is None:
            continue
        configured = provider.api_base if spec.is_local else provider.api_key
        if spec.is_oauth:
            providers[spec.label] = "OAuth"
        elif configured:
            providers[spec.label] = "configured"

    config_path = get_config_path()
    summary = {
        "config": str(config_path),
        "config_exists": config_path.is_file(),
        "workspace": str(paths.workspace),
        "state": str(paths.state),
        "model": config.base.agents.defaults.model,
        "memory": memory_status,
        "providers": providers,
    }
    foreground = resolve_foreground_paths(config.base)
    if foreground != paths:
        summary.update(run_workspace=str(foreground.workspace), run_state=str(foreground.state))
    return summary


def print_system_summary(summary: dict[str, Any]) -> None:
    console = Console()
    console.print(f"{__logo__} Keeper Status", style="bold")
    suffix = "" if summary["config_exists"] else " (defaults)"
    console.print(f"Config: {summary['config']}{suffix}", markup=False)
    for key in ("workspace", "state", "run_workspace", "run_state", "model", "memory"):
        if key in summary:
            console.print(f"{key.replace('_', ' ').capitalize()}: {summary[key]}", markup=False)
    providers = ", ".join(f"{label} ({state})" for label, state in summary["providers"].items())
    console.print(f"Providers: {providers or 'none configured'}", markup=False)
