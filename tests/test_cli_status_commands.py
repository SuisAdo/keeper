"""CLI tests for ``keeper status``.

The command combines system configuration with persisted event and ticket totals.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from keeper.cli.commands import app
from keeper.config.loader import set_config_path

runner = CliRunner()


@pytest.fixture
def tmp_config(tmp_path: Path) -> Path:
    cfg = tmp_path / "config.json"
    set_config_path(cfg)
    yield cfg
    set_config_path(None)  # type: ignore[arg-type]


def test_status_help_works() -> None:
    """``keeper status --help`` lists the command without error."""
    r = runner.invoke(app, ["status", "--help"])
    assert r.exit_code == 0
    assert "Show Keeper status" in r.stdout


def test_status_without_config_still_runs(tmp_config: Path) -> None:
    """Status runs even when no config file exists (load_config returns defaults)."""
    r = runner.invoke(app, ["status"])
    assert r.exit_code == 0
    assert "Keeper Status" in r.stdout
    assert "Config:" in r.stdout
    assert "Workspace:" in r.stdout
    assert "State:" in r.stdout
    assert "Orchestrator" in r.stdout
    assert "events_total" in r.stdout


def test_status_reports_current_project_workspace(
    tmp_config: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    product_home = tmp_path / "keeper-home"
    monkeypatch.setenv("KEEPER_HOME", str(product_home))
    monkeypatch.chdir(project)

    r = runner.invoke(app, ["status", "--json"])

    assert r.exit_code == 0
    summary = json.loads(r.stdout)
    workspace = product_home / "workspace"
    assert summary["workspace"] == summary["state"] == str(workspace)
    assert summary["database"] == str(workspace / "keeper.db")
    assert summary["run_workspace"] == str(project)
    assert Path(summary["run_state"]).parent == product_home / "projects"
    assert summary["mode"] == "observe"
    assert summary["events_total"] == 0
    assert not workspace.exists()


def test_status_with_existing_config_shows_model(tmp_config: Path) -> None:
    """When the config file exists, the active model + provider rows are listed."""
    from keeper.config.loader import save_config
    from keeper.config.schema import Config

    cfg_obj = Config()
    cfg_obj.providers.anthropic.api_key = "test-anthropic-key"
    save_config(cfg_obj)

    r = runner.invoke(app, ["status"])
    assert r.exit_code == 0
    assert "Model:" in r.stdout
    assert "Anthropic" in r.stdout
    assert "test-anthropic-key" not in r.stdout

    result = runner.invoke(app, ["status", "--config", str(tmp_config), "--json"])
    assert result.exit_code == 0
    summary = json.loads(result.stdout)
    assert summary["config_exists"] is True
    assert summary["model"] == cfg_obj.agents.defaults.model
    assert summary["providers"]["Anthropic"] == "configured"
    assert "test-anthropic-key" not in result.stdout


def test_status_marks_oauth_providers_distinctly(tmp_config: Path) -> None:
    """OAuth-based providers (openai_codex, github_copilot) display ``OAuth`` flag."""
    from keeper.config.loader import save_config
    from keeper.config.schema import Config

    save_config(Config())

    r = runner.invoke(app, ["status"])
    assert r.exit_code == 0

    assert "OAuth" in r.stdout


def test_status_reports_explicit_memory_off(tmp_config: Path) -> None:
    from keeper.config.loader import save_config
    from keeper.config.schema import Config
    from keeper.config.update import set_memory_backend

    save_config(Config())
    set_memory_backend(None)

    r = runner.invoke(app, ["status"])

    assert r.exit_code == 0
    assert "Memory:" in r.stdout
    assert "disabled" in r.stdout
