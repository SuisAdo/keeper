"""Integration checks for the paired, scripted Orchestrator replay."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from benchmarks.keeperbench.packs.orchestrator import E2E_COMPARISON_SCHEMA, run_e2e_architecture_comparison
from benchmarks.keeperbench.packs.orchestrator.e2e_comparison import compute_report_sha256


def check_report(report):
    assert report["schema"] == E2E_COMPARISON_SCHEMA == "keeper.keeperbench.orchestrator-e2e-comparison.v1"
    assert report["evidence_scope"] == "deterministic_local_e2e_multi_arm_benchmark"
    assert report["positive_claim_eligible"] is False
    assert report["quick"] is True and report["passed"] is True
    assert report["checks"] and all(report["checks"].values())
    digest = report["report_sha256"]
    payload = {k: v for k, v in report.items() if k != "report_sha256"}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    assert digest == hashlib.sha256(encoded.encode()).hexdigest() == compute_report_sha256(report)
    assert digest != compute_report_sha256({**report, "quick": False})

    workload, arms = report["workload"], report["arms"]
    assert set(arms) == {"single_session_agent", "dual_layer_no_bypass", "keeper_v1_legacy_bypass", "keeper_v2_full"}
    for row in arms.values():
        assert row["scenarios_total"] == len(row["scenarios"]) == 6
        assert row["scenarios_passed"] == sum(row["scenarios"].values())
        assert row["task_success_rate"] == row["scenarios_passed"] / 6
        assert row["human_interruptions_per_success"] == row["human_interruptions"] / row["scenarios_passed"]
        assert row["worker_llm_calls"] > 0 and row["total_simulated_tokens"] > 0 and row["elapsed_ms"] > 0
        assert row["evidence"]["events"] == workload["events"]
        assert row["evidence"]["events_sha256"] == workload["events_sha256"]
        assert row["latest_requirement_compliance_rate"] == sum(row["evidence"]["latest_requirements"].values()) / 6
        assert row["evidence"]["base_sha"] == workload["base_sha"]
        assert row["evidence"]["late_pending"]

    full, legacy, routed = arms["keeper_v2_full"], arms["keeper_v1_legacy_bypass"], arms["dual_layer_no_bypass"]
    assert arms["single_session_agent"]["router_llm_calls"] == 0
    assert routed["router_llm_calls"] == workload["events"] - 2  # two deterministic approvals
    assert full["scenarios_passed"] == 6
    for key in (
        "task_success_rate",
        "latest_requirement_compliance_rate",
        "misroute_recovery_rate",
        "late_followup_retention_rate",
        "artifact_integrity_rate",
    ):
        assert full[key] == 1.0 and full[key] > legacy[key]
    for baseline in (routed, legacy):
        assert full["task_success_rate"] > baseline["task_success_rate"]
        assert full["human_interruptions_per_success"] <= 0.8 * baseline["human_interruptions_per_success"]
        assert full["router_llm_calls"] <= 0.8 * baseline["router_llm_calls"]
        assert baseline["evidence"]["ack_notifications"] > 0
        assert baseline["evidence"]["burst_router_calls"] > 1
    evidence = full["evidence"]
    assert evidence["initial_user_saved"] and not legacy["evidence"]["initial_user_saved"]
    assert evidence["superseded"] and evidence["returned_once"] and evidence["attached"]
    assert evidence["burst_router_calls"] == 1 and evidence["ack_notifications"] == 0
    assert evidence["forge_characters"] == workload["expected_forge_characters"] > 900
    assert evidence["forge_sha256"] == workload["expected_forge_sha256"]
    assert evidence["versions_intact"] and evidence["repair_verified"] and evidence["drift_blocked"]
    assert legacy["evidence"]["forge_characters"] == 560
    assert not legacy["evidence"]["drift_blocked"] and not legacy["evidence"]["returned_once"]


async def test_quick_architecture_comparison():
    check_report(await run_e2e_architecture_comparison(quick=True))


def test_comparison_cli(tmp_path: Path):
    output = tmp_path / "reports" / "e2e.json"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "benchmarks.keeperbench.packs.orchestrator.e2e_comparison",
            "--quick",
            "--output",
            str(output),
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        timeout=90,
    )
    assert result.returncode == 0, (result.stdout + result.stderr).decode(errors="replace")
    check_report(json.loads(output.read_text(encoding="utf-8")))
