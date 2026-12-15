"""Deterministic, offline KeeperBench experiments for the Orchestrator runtime."""

__all__ = ["ORCHESTRATOR_EXPERIMENT_SCHEMA", "E2E_COMPARISON_SCHEMA", "run_e2e_architecture_comparison"]

ORCHESTRATOR_EXPERIMENT_SCHEMA = "keeper.keeperbench.orchestrator-experiments.v1"


def __getattr__(name: str):
    # Keep both python -m entry points unloaded until actually requested.
    if name in ("E2E_COMPARISON_SCHEMA", "run_e2e_architecture_comparison"):
        from . import e2e_comparison

        return getattr(e2e_comparison, name)
    raise AttributeError(name)
