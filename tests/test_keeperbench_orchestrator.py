"""Offline integration coverage for the Orchestrator KeeperBench pack."""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path

import pytest

from benchmarks.keeperbench.packs.orchestrator import experiments
from benchmarks.keeperbench.packs.orchestrator.experiments import (
    ORCHESTRATOR_EXPERIMENT_SCHEMA,
    run_admission_and_policy_experiment,
    run_all_orchestrator_experiments,
    run_subscription_bypass_experiment,
    run_watchdog_and_recovery_experiment,
    run_worktree_isolation_and_verifier_experiment,
)


async def test_admission_and_policy():
    result = await run_admission_and_policy_experiment(43)
    assert result["passed"] is True
    assert result["total_events_submitted"] == 43
    assert result["unique_events"] == 39
    assert result["duplicate_events"] == 4
    assert result["duplicate_dropped_rate"] == result["self_echo_intercept_rate"] == 1
    assert result["unauthorized_command_deny_rate"] == 1
    assert result["observe_mode_inferred_dispatched"] == 0
    assert result["observe_mode_audit_logged"] == result["expected_inferred"] == 16
    assert result["auto_mode_proactive_precision"] == result["auto_mode_proactive_recall"] == 1


async def test_subscription_bypass():
    result = await run_subscription_bypass_experiment(threads=2, followups_per_thread=5, router_simulated_delay_ms=1)
    assert result["passed"] is True
    assert result["control_router_llm_calls"] == 12
    assert result["treatment_router_llm_calls"] == 2
    assert result["router_call_reduction_percent"] == 83.33
    assert result["all_followups_delivered_in_order"] is True
    first, second = result["pairs"]
    assert first["arm_order"] == ["router_every_event", "subscription_direct_bypass"]
    assert second["arm_order"] == first["arm_order"][::-1]
    control, treatment = result["control_elapsed_ms"], result["treatment_elapsed_ms"]
    assert control > 0 and treatment > 0
    assert result["latency_reduction_percent"] == pytest.approx((1 - treatment / control) * 100, abs=0.005)


async def test_worktree_isolation_and_verifier():
    result = await run_worktree_isolation_and_verifier_experiment(4)
    assert result["passed"] is True
    assert result["concurrent_tickets"] == 4
    assert result["candidate_ready_count"] == 2
    assert result["verification_failed_count"] == result["blocked_count"] == 1
    assert result["false_positive_catch_rate"] == 1
    assert result["main_repo_clean_after_run"] is True
    assert result["cross_worktree_pollution_count"] == result["verifier_worktree_leftovers"] == 0


async def test_watchdog_and_recovery():
    result = await run_watchdog_and_recovery_experiment(3)
    assert result["passed"] is True
    assert result["stall_timeout_hit_rate"] == result["error_loop_hit_rate"] == result["budget_exceeded_hit_rate"] == 1
    assert result["recovered_orphans"] == result["orphan_tickets"] == 3
    assert result["lost_tickets"] == 0


def _check_report(report):
    assert report["schema"] == ORCHESTRATOR_EXPERIMENT_SCHEMA == "keeper.keeperbench.orchestrator-experiments.v1"
    assert report["quick"] is True
    assert report["all_passed"] is True
    assert report["environment"]["python_version"] == platform.python_version()
    assert "git_commit" in report["environment"]
    assert set(report["experiments"]) == {
        "admission_and_policy",
        "subscription_bypass",
        "worktree_isolation_and_verifier",
        "watchdog_and_recovery",
    }
    for item in [report, *report["experiments"].values()]:
        assert item["evidence_scope"] == "deterministic_local_orchestrator_benchmark"
        assert item["positive_claim_eligible"] is False
    assert all(item["passed"] is True for item in report["experiments"].values())
    payload = {key: value for key, value in report.items() if key != "report_sha256"}
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    assert report["report_sha256"] == hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def test_report_schema_and_digest():
    _check_report(await run_all_orchestrator_experiments(quick=True))


def test_cli_writes_report(tmp_path: Path):
    output = tmp_path / "report.json"
    completed = subprocess.run(
        [sys.executable, "-m", "benchmarks.keeperbench.packs.orchestrator.experiments", "--quick", "--output", str(output)],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        timeout=90,
    )
    assert completed.returncode == 0, completed.stderr.decode(errors="replace")
    assert completed.stdout.count(b"PASS") == 4
    _check_report(json.loads(output.read_text(encoding="utf-8")))


async def test_missing_git_reports_failure_and_keeps_other_results(tmp_path: Path, monkeypatch):
    def missing_git(*args):
        raise FileNotFoundError("git")

    output = tmp_path / "report.json"
    monkeypatch.setattr(experiments, "_git", missing_git)
    monkeypatch.setattr(sys, "argv", ["experiments", "--quick", "--output", str(output)])
    assert await experiments._main() == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["environment"]["git_commit"] is None
    assert report["all_passed"] is False
    results = report["experiments"]
    assert results["worktree_isolation_and_verifier"]["passed"] is False
    assert results["watchdog_and_recovery"]["passed"] is True
