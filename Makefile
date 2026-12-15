# Keeper development and checkout-only KeeperBench campaigns.
RUN = uv run --frozen --extra dev
BENCH = $(RUN) python -m benchmarks.keeperbench
SOURCES = keeper benchmarks/keeperbench
COMMIT_RANGE ?= origin/main..HEAD
KEEPER_CALL_EFFICIENCY_OUTPUT ?= .keeper/evidence/call-efficiency-cost-current
KEEPER_TRACING_OUTPUT ?= .keeper/evidence/tracing-overhead-current

.PHONY: help install install-deps format check lint lint-python smoke test test-python test-retained build ci clean
.PHONY: keeperbench keeperbench-smoke keeperbench-orchestrator keeperbench-orchestrator-quick keeperbench-reproduce
.PHONY: keeperbench-scorecard-estimate keeperbench-scorecard-ship keeperbench-scorecard-score
.PHONY: keeperbench-runtime-scheduler keeperbench-runtime-tools keeperbench-runtime-live-plan keeperbench-runtime-live-run keeperbench-runtime-live-verify
.PHONY: keeperbench-call-efficiency-plan keeperbench-call-efficiency-preflight keeperbench-call-efficiency-run keeperbench-call-efficiency-verify
.PHONY: keeperbench-tracing-plan keeperbench-tracing-run keeperbench-tracing-verify
.PHONY: verify-channels verify-turn-evidence check-commits check-pr-title check-large-files

help:
	@echo "Keeper development"
	@echo "  install                       Install Keeper, development dependencies and hooks"
	@echo "  install-deps                  Install from uv.lock without changing hooks"
	@echo "  format / lint                 Format or check Keeper and KeeperBench"
	@echo "  check                         Run lint, CLI smoke checks and quick orchestrator experiments"
	@echo "  test                          Run the Python test suite with optional dependencies"
	@echo "  build                         Build the Keeper wheel and source archive"
	@echo "  ci                            Run checks, tests and packaging"
	@echo "KeeperBench offline experiments"
	@echo "  keeperbench-orchestrator       Run all event, ticket, worktree and recovery experiments"
	@echo "  keeperbench-orchestrator-quick Run small workloads for each experiment"
	@echo "  keeperbench-smoke              Check the scheduler, runtime, MCP and report rebuild"
	@echo "  keeperbench-runtime-scheduler  Run deterministic scheduler experiments"
	@echo "  keeperbench-runtime-tools      Run the tool scheduler microbenchmark"
	@echo "KeeperBench campaigns"
	@echo "  keeperbench                    Run calibration and formal evaluation (paid)"
	@echo "  keeperbench-reproduce          Rebuild the scorecard from evidence or approved runs"
	@echo "  keeperbench-scorecard-*        estimate / ship / score"
	@echo "  keeperbench-runtime-live-*     plan / run / verify"
	@echo "  keeperbench-call-efficiency-*  plan / preflight / run / verify"
	@echo "  keeperbench-tracing-*          plan / run / verify"

install-deps:
	uv sync --frozen --extra dev --dev

install: install-deps
	$(RUN) pre-commit install
	$(RUN) pre-commit install --hook-type commit-msg

format:
	$(RUN) ruff format $(SOURCES)

lint: lint-python

lint-python:
	$(RUN) ruff check $(SOURCES)
	$(RUN) ruff format --check $(SOURCES)

smoke:
	$(RUN) keeper --help
	$(RUN) keeper tickets --help
	$(RUN) python -c "import keeper, keeper.orchestrator, keeper.cli.commands, benchmarks.keeperbench.packs.orchestrator.experiments"

check: lint smoke keeperbench-orchestrator-quick

test test-retained: test-python

test-python:
	$(RUN) --all-extras pytest tests -q --strict-markers

keeperbench-orchestrator:
	$(BENCH).packs.orchestrator.experiments

keeperbench-orchestrator-quick:
	$(BENCH).packs.orchestrator.experiments --quick

keeperbench-smoke:
	$(BENCH) --mode smoke

keeperbench:
	$(BENCH) --mode ship

keeperbench-reproduce:
	$(BENCH).reproduce

keeperbench-scorecard-estimate:
	$(BENCH).scorecard_campaign estimate

keeperbench-scorecard-ship:
	$(BENCH).scorecard_campaign ship \
		$(if $(KEEPER_SCORECARD_RUNTIME_EVIDENCE),--runtime-evidence "$(KEEPER_SCORECARD_RUNTIME_EVIDENCE)",)

keeperbench-scorecard-score:
	@test -n "$$KEEPER_SCORECARD_FORMAL_SUMMARY" || (echo "KEEPER_SCORECARD_FORMAL_SUMMARY is required" >&2; exit 2)
	$(BENCH).scorecard \
		--formal-summary "$$KEEPER_SCORECARD_FORMAL_SUMMARY" \
		$(if $(KEEPER_SCORECARD_RUNTIME_EVIDENCE),--runtime-evidence "$(KEEPER_SCORECARD_RUNTIME_EVIDENCE)",) \
		$(if $(KEEPER_SCORECARD_TOKENWISE_REPORT),--tokenwise-report "$(KEEPER_SCORECARD_TOKENWISE_REPORT)",) \
		$(if $(KEEPER_SCORECARD_PREREGISTERED),--scoring-spec-preregistered,)

keeperbench-runtime-scheduler:
	$(BENCH).packs.runtime.scheduler_experiments

keeperbench-runtime-tools:
	$(BENCH).packs.runtime.tool_execution_experiments

keeperbench-runtime-live-plan:
	$(BENCH).packs.runtime.live_scheduler_experiment plan

keeperbench-runtime-live-run:
	@test -n "$$KEEPER_LIVE_PERF_APPROVAL_DIGEST" || (echo "KEEPER_LIVE_PERF_APPROVAL_DIGEST is required" >&2; exit 2)
	@test -n "$$KEEPER_LIVE_PERF_APPROVED_CNY" || (echo "KEEPER_LIVE_PERF_APPROVED_CNY is required" >&2; exit 2)
	$(BENCH).packs.runtime.live_scheduler_experiment run \
			--approval-digest "$$KEEPER_LIVE_PERF_APPROVAL_DIGEST" \
			--approved-cny "$$KEEPER_LIVE_PERF_APPROVED_CNY"

keeperbench-runtime-live-verify:
	@test -n "$$KEEPER_LIVE_PERF_EVIDENCE" || (echo "KEEPER_LIVE_PERF_EVIDENCE is required" >&2; exit 2)
	$(BENCH).packs.runtime.live_scheduler_experiment verify \
			--evidence "$$KEEPER_LIVE_PERF_EVIDENCE"

keeperbench-call-efficiency-plan keeperbench-call-efficiency-preflight keeperbench-call-efficiency-run keeperbench-call-efficiency-verify:
	$(BENCH).tokenwise_cost_campaign \
		--mode $(if $(filter keeperbench-call-efficiency-run,$@),formal,$(patsubst keeperbench-call-efficiency-%,%,$@)) \
		--output-root "$(KEEPER_CALL_EFFICIENCY_OUTPUT)" \
		$(if $(filter keeperbench-call-efficiency-preflight keeperbench-call-efficiency-run,$@),--execute-paid-campaign,)

keeperbench-tracing-plan keeperbench-tracing-run keeperbench-tracing-verify:
	$(BENCH).packs.tracing.overhead_experiment \
		$(patsubst keeperbench-tracing-%,%,$@) \
		--output-root "$(KEEPER_TRACING_OUTPUT)" \
		$(if $(KEEPER_TRACING_COMMIT),--keeper-commit "$(KEEPER_TRACING_COMMIT)",)

verify-channels:
	$(RUN) --extra channels python scripts/verify_channels.py \
		--output-root .keeper/evidence/channels

verify-turn-evidence:
	$(RUN) --extra channels python scripts/verify_turn_evidence.py \
		--output-root .keeper/evidence/turns

build:
	uv build

check-commits:
	PYTHONPATH=. $(RUN) python scripts/check_commit_messages.py $(COMMIT_RANGE)

check-pr-title:
	PYTHONPATH=. $(RUN) python scripts/check_pr_title.py

check-large-files:
	PYTHONPATH=. $(RUN) python scripts/check_large_files.py $(COMMIT_RANGE)

ci: check test build

clean:
	rm -rf .pytest_cache .ruff_cache .uv-cache .mypy_cache htmlcov dist build
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
