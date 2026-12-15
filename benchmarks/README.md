# Keeper benchmarks

[KeeperBench](keeperbench/README.md) runs from a source checkout. It imports the Keeper runtime and is excluded from the `keeper` wheel. Use Python 3.12 and Git. Install the development environment with `uv sync --frozen --extra dev --dev`, activate it and run the commands below from the repository root.

## Start with the offline orchestrator suite

```sh
python -m benchmarks.keeperbench.packs.orchestrator.experiments --output .keeper/evidence/keeperbench-orchestrator/report.json
```

The suite exercises admission and policy, subscription routing, isolated Git repairs with clean verification, and Watchdog recovery. It uses scripted model responses and requires no provider credentials. Look for `all_passed` and inspect each experiment's `passed` field. [The experiment guide](keeperbench/README.md) explains the fixtures, failure cases and limits.

## Choose a check

| Goal | Entry point | Scope |
| --- | --- | --- |
| Check the four orchestrator paths quickly | `python -m benchmarks.keeperbench.packs.orchestrator.experiments --quick --output .keeper/evidence/keeperbench-orchestrator/quick.json` | Smaller offline inputs, separate report |
| Check scheduling, the runtime, local MCP transport and report rebuilding | `python -m benchmarks.keeperbench --mode smoke` | Separate credential-free smoke suite |
| Review the scorecard budget | `make keeperbench-scorecard-estimate` | Estimate for the scorecard campaign |

The [Makefile](../Makefile) also defines provider-backed experiments. The general `benchmarks.keeperbench` entry point defaults to `ship`, which can make paid requests. Specify `--mode smoke` for the offline check above. Keep reports, logs and trial artifacts under `.keeper/evidence/` and out of Git.
