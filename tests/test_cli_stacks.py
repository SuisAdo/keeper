"""Tests for CLI hook and token strategy assembly."""

from __future__ import annotations

import pytest

from keeper.agent.hook import AgentHook, CompositeHook
from keeper.cli._hooks_stack import build_hooks_stack
from keeper.cli._token_wise_stack import install_from_config


class TestBuildHooksStack:
    def test_no_inputs_yields_empty_composite(self):
        chain = build_hooks_stack()
        assert isinstance(chain, CompositeHook)
        assert len(chain) == 0

    def test_extra_hooks_only(self):
        class _A(AgentHook):
            pass

        class _B(AgentHook):
            pass

        hooks = [_A(), _B()]
        chain = build_hooks_stack(extra_hooks=iter(hooks))
        assert list(chain) == hooks


class TestInstallFromConfig:
    """Verify the token_wise ``install_from_config`` helper still works
    after relocation to the CLI tier."""

    def test_returns_strategy_registry(self):
        from keeper.config.keeper import TokenWiseConfig
        from keeper.token_wise import StrategyRegistry

        cfg = TokenWiseConfig()
        registry = install_from_config(cfg)
        assert isinstance(registry, StrategyRegistry)

    def test_disabled_config_yields_empty_registry(self):
        from keeper.config.keeper import TokenWiseConfig
        from keeper.token_wise import StrategyRegistry

        cfg = TokenWiseConfig(enabled=False)
        registry = install_from_config(cfg)
        assert isinstance(registry, StrategyRegistry)

        assert len(registry) == 0

    def test_none_config_yields_empty_registry(self):
        from keeper.token_wise import StrategyRegistry

        registry = install_from_config(None)
        assert isinstance(registry, StrategyRegistry)
        assert len(registry) == 0

    def test_module_path(self):
        """Pin the new canonical import path so future refactors
        catch any test still trying ``keeper.token_wise.install``."""
        from keeper.cli import _token_wise_stack

        assert hasattr(_token_wise_stack, "install_from_config")

    def test_old_module_path_is_gone(self):
        with pytest.raises(ModuleNotFoundError):
            import keeper.token_wise.install  # noqa: F401
