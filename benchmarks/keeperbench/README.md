# KeeperBench

KeeperBench is Keeper's checkout-only evaluation suite. Start with the offline [orchestrator experiments](packs/orchestrator/experiments.py) to check how a maintenance request moves through the event bus, Router, worker pool, verifier and Watchdog.

## Reproduce the orchestrator experiments

Use Python 3.12, Git with worktree support and a writable checkout. From the Keeper source root, install dependencies with `uv sync --frozen --extra dev --dev` and activate the virtual environment. The suite creates temporary repositories and uses scripted providers. It needs no credentials or running Keeper service.

Run a small smoke workload first if desired.

```sh
python -m benchmarks.keeperbench.packs.orchestrator.experiments --quick --output .keeper/evidence/keeperbench-orchestrator/quick.json
```

Run the full workload for the counts below.

```sh
python -m benchmarks.keeperbench.packs.orchestrator.experiments --output .keeper/evidence/keeperbench-orchestrator/report.json
```

`--output` selects the JSON file. The runner creates its parent directory and overwrites that file on subsequent runs. Both `make keeperbench-orchestrator` and `make keeperbench-orchestrator-quick` use the default `report.json` path. Use separate files to retain both results.

## Four-arm end-to-end comparison

The suite includes a fifth result at `e2e_architecture_comparison`, alongside the original four entries under `experiments`. Its `passed` flag contributes to `all_passed`. Run the comparison alone with the following command.

```sh
python -m benchmarks.keeperbench.packs.orchestrator.e2e_comparison --output .keeper/evidence/keeperbench-orchestrator/e2e-comparison.json
```

Each arm starts from a separate copy of the same temporary Git commit and replays the same ordered events. The report checks each SQLite inbox digest after normalizing generated ticket references. The provider uses only visible instructions and tools. A local Forge records the submitted Issue bodies.

| Arm under `arms` | Execution |
| --- | --- |
| `single_session_agent` | One sequential AgentLoop, one conversation and a shared checkout. Approval delivers the last response. |
| `dual_layer_no_bypass` | Isolated workers with current safeguards. Every request goes through the Router individually. Approval commands use the deterministic command path. |
| `keeper_v1_legacy_bypass` | Simulated older behavior on current lanes. Workers receive deltas, omit the initial user turn from history, close without a final unread check and report every reply with a 560-character limit. No decision ledger, return tool, cross-source attachment, Router batching or drift check. |
| `keeper_v2_full` | Current Router, subscription bypass, worker tools, versioned artifacts, independent verifier and Watchdog. |

The six scenarios check a revised version requirement against the active decision ledger, automatic return of an unrelated question while retaining the draft, authorized Feishu-to-GitHub continuation, concurrent first posts, a follow-up during the final model call, and full draft delivery with quiet acknowledgements, a real repair and a blocked tool cycle. A barrier holds the only worker slot during the burst. The full run queues 14 messages and includes five acknowledgement turns. `--quick` uses seven and two while retaining all scenarios.

Each scenario contributes one success and one final requirement check. Recovery, late retention and long-body integrity each have one opportunity. Interruptions count outbound replies and alerts across the entire replay, divided by successful scenarios. A confirmation-only turn must be silent to pass the delivery scenario. Simulated tokens are the compact JSON character count for input messages, tool definitions and output divided by four, rounded up per call. Elapsed time is descriptive.

The gate requires full quality on all five rates and at least 20% fewer Router calls and interruptions per success than each two-layer baseline. This is a fixed threshold for this workload. The schema is `keeper.keeperbench.orchestrator-e2e-comparison.v1`, with `evidence_scope = "deterministic_local_e2e_multi_arm_benchmark"` and `positive_claim_eligible = false`. The sample cannot establish a production SLA or a statistically significant improvement.

## What the four original experiments check

| Key under `experiments` | Full workload | Passing behavior |
| --- | --- | --- |
| `admission_and_policy` | Replay the same 2,000 deliveries in each of `observe` and `auto`. Each mix contains 200 duplicates and 800 inferred signals. | Deduplicate by idempotency key, intercept self-echoes, deny unauthorized commands and audit each unique event. Observe the inferred signals in the first mode and route them in the second. |
| `subscription_bypass` | Pair two routing strategies across 20 threads, each with one initial request and five follow-ups. Alternate which strategy runs first. | The control calls the Router 120 times. Keeping the subscription active yields 20 calls. Both arms must deliver the follow-ups in order to the correct ticket session. |
| `worktree_isolation_and_verifier` | Dispatch six tickets concurrently in a temporary Git repository. Script three valid changes, two incorrect changes and one empty patch. Run `python -m unittest` in fresh worktrees. | Three candidates are ready, two fail verification on actual assertions and one is blocked. Check the patch evidence, original checkout, isolation between repairs and cleanup of verification trees. |
| `watchdog_and_recovery` | Inject a stalled heartbeat, repeated identical tool failures and a cost overrun. Reopen a SQLite database with five in-flight tickets. | Confirm cancellation and expected states for all three faults. Recover five tickets with their session keys, remove stale heartbeats and verify that another recovery pass does no duplicate work. |

The quick run uses 40 deliveries per policy mode, two threads with two follow-ups each, four concurrent repair tickets and two interrupted tickets. The recovery fixture disables `auto_recover_on_startup` so it can inspect `interrupted_recoverable` before any new work starts.

## Read and verify a report

- A successful run exits with `0` and writes `all_passed: true`. Failed experiment checks produce exit code `1`. Inspect `passed` for each entry. An exception is recorded as `error_type` so the remaining experiments can run.
- `quick` identifies the workload. `environment` records the Python version and the checkout's Git commit when available. A commit ID alone does not capture uncommitted changes.
- `report_sha256` covers the canonical JSON without the digest field. To verify a saved report, run the following Python from the source root.

```python
import json
from pathlib import Path
from benchmarks.keeperbench.canonical import canonical_digest

path = Path(".keeper/evidence/keeperbench-orchestrator/report.json")
report = json.loads(path.read_text(encoding="utf-8"))
expected = report.pop("report_sha256")
if canonical_digest(report) != expected:
    raise ValueError("Report digest mismatch")
print(report["all_passed"])
```

The schema is `keeper.keeperbench.orchestrator-experiments.v1`. The report and each experiment carry `evidence_scope = "deterministic_local_orchestrator_benchmark"` and `positive_claim_eligible = false`. See the [contract tests](../../tests/test_keeperbench_orchestrator.py).

### Interpreting the numbers

The full subscription experiment simulates 15 ms per Router call. Its 100 avoided calls follow from the fixed thread structure. The elapsed times and report digest can change between runs. Admission precision and recall describe only the labeled input mix. The verifier catches deliberately incorrect changes in a small test repository. None of these results establishes real model repair quality, live channel reliability, production latency or a cost saving.

## Other evaluation paths

The broader [campaign](campaign.py) and [scorecard](scorecard_campaign.py) have separate inputs and reports. Use the [Makefile](../../Makefile) to select a target.

| Target | Use |
| --- | --- |
| `make keeperbench-smoke` | Run the deterministic scheduler, runtime, local MCP and report-rebuild checks without a provider call |
| `make keeperbench-runtime-scheduler` and `make keeperbench-runtime-tools` | Inspect scheduler and tool execution experiments separately |
| `make keeperbench-scorecard-estimate` | Estimate the frozen scorecard campaign budget |
| `make keeperbench-reproduce` | Reuse compatible formal, runtime and token-cost evidence through the [reproduction runner](reproduce.py) |

For artifact reuse, set `KEEPER_SCORECARD_FORMAL_SUMMARY`, `KEEPER_SCORECARD_RUNTIME_EVIDENCE` and `KEEPER_SCORECARD_TOKENWISE_REPORT` to the corresponding paths. Keep the formal summary with its manifest. Leave `KEEPER_BENCH_EXECUTE_PAID` unset to prevent the reproduction runner from starting missing paid stages.

**Paid runs** include `make keeperbench` and `make keeperbench-scorecard-ship`. Review the suite, provider configuration and budget before starting them. The general `python -m benchmarks.keeperbench` command defaults to `ship`. Select `--mode smoke` explicitly for its offline path.

For campaign evidence, check completeness (`ship_complete`), measurement validity (`measurement_valid`) and eligibility for each claimed result (`positive_claim_eligible`) separately. Keep failed trials in the evidence and keep generated artifacts out of Git.
