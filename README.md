# Keeper

[简体中文](README.zh-CN.md) · [Quick start](#quick-start) · [KeeperBench](benchmarks/keeperbench/README.md)

Keeper is an event-driven maintenance agent for open-source projects. It stays online to watch Feishu conversations and receive Gitee and GitHub webhooks. A maintainer can report a failing test, add a reproduction in the same thread, then review a patch and the results of replaying it in a clean Git worktree.

## From event to review

```mermaid
flowchart TD
    IM["Feishu chats"] --> Bus["Event bus · deduplication"]
    Hooks["Gitee / GitHub webhooks"] --> Bus
    Bus --> Gate["Admission and policy"]
    Gate -->|New request| Router["Router · create or bind a ticket"]
    Gate -->|Subscribed follow-up| Direct["Direct dispatch"]
    Router --> Pool["Background worker pool"]
    Direct --> Pool
    Pool -->|Code fix| Repair["Ticket Git worktree"]
    Repair --> Verify["Replay patch and test in a clean worktree"]
    Verify -->|Pass| Review["Human approval by default"]
    Pool -->|Issue draft| Review
    Review --> Delivery["Local artifact or remote Issue / PR"]
    Gate -.-> Store[("SQLite WAL · events, tickets, heartbeats")]
    Pool -.-> Store
    Store -.-> Watch["Watchdog"]
    Watch -.->|Interrupt or recover| Pool
```

| Capability | How Keeper handles it |
| --- | --- |
| Admission | The event bus deduplicates deliveries and records policy decisions. Explicit commands take priority over subscriptions. A new Issue, failed CI run or error signal can qualify for proactive handling. |
| Coordination | The Router can batch compatible posts in one thread. Subscribed follow-ups go straight to the worker, which can return an unrelated event for a fresh policy check and separate routing. |
| Continuity | A decision ledger keeps the original goal and active constraints. A worker checks for unread updates before closing. A maintainer, the original requester or the system can attach a new thread to continue the ticket across sources. |
| Execution | Each ticket has its own session. Work runs serially within a ticket and concurrently across tickets, with a default limit of three. Code fixes use separate Git worktrees by default. |
| Verification | Keeper replays the patch against the base commit in a fresh worktree and runs the configured checks. The evidence includes the patch SHA-256, changed files, commands, exit code and a log excerpt. |
| Persistence and recovery | SQLite WAL stores ticket state. The Watchdog checks for stalls, repeated errors, budget overruns and goal drift, including action cycles, out-of-scope edits and repeated verification without progress. It can resume in-flight tickets on restart. |
| Delivery | Keeper stores full draft versions and suppresses repeat approval prompts for acknowledgements. Approval rechecks the patch digest. Delivery stays local unless a Forge provider is configured. |

The [service](keeper/orchestrator/service.py) connects the [event pipeline](keeper/orchestrator/pipeline/), [Router](keeper/orchestrator/router.py), [worker pool](keeper/orchestrator/worker/) and [Watchdog](keeper/orchestrator/watchdog.py).

## Quick start

### 1. Install from the checkout

Use Python **3.12**, Git and uv. Run this from the Keeper source root.

```sh
uv sync --frozen --extra dev --dev
```

Activate the environment with `source .venv/bin/activate` on Bash or `.\.venv\Scripts\Activate.ps1` on PowerShell. Alternatively, run `pip install -e ".[dev]"` in an active Python 3.12 environment. For Feishu, add `--extra channel-feishu` to the uv command or install `".[dev,channel-feishu]"` with pip.

### 2. Try the policy without credentials

```sh
keeper emit --workspace .keeper/probe --mode observe --kind ci.failed --thread probe-ci --text "build failed" --json
keeper emit --workspace .keeper/probe --mode observe --role member --thread probe-fix --text "/fix wrong total" --json
keeper status --workspace .keeper/probe --json
```

With the default policy, the first event returns `processing_status: observed` and the second returns `denied`. The probe persists events and audits. Accepted requests can create local tickets, but `emit` never calls a model, starts a worker or delivers remotely. The service does not automatically pick up those probe tickets.

### 3. Configure and start the service

```sh
keeper onboard --skip-memory
```

Choose a model with tool calling. The wizard disables external memory and normally sends a real test request that may incur charges. Add `--skip-test` to skip that first turn. The default configuration file is `~/.keeper/config.json`. Set `KEEPER_HOME` to change the home directory.

Before enabling repairs, merge this example into the configuration and adapt the command to the target project. Keep the existing provider and channel settings.

```json
{
  "orchestrator": {
    "policy": { "mode": "observe", "maintainers": ["ou_your_open_id"] },
    "worker": { "acceptance_commands": ["python -m unittest"] },
    "forge": { "require_human_approval": true }
  }
}
```

**The default acceptance list is empty.** In that case, a successful replay can qualify a patch without running tests. Verify that your command discovers the intended tests. Worktrees isolate files, while acceptance commands run on the host.

Connect at least one event source before trying a real ticket. See the [configuration model](keeper/config/keeper.py) for all options.

- For [Feishu](docs/onboarding/feishu.zh-CN.md), enable the bot during onboarding, subscribe to `im.message.receive_v1` over WebSocket and restrict `channels.feishu.allow_from` to trusted sender IDs. Use the maintainer's `open_id` in the policy above.
- For repository events, set `gitee_secret` or `github_secret` under `orchestrator.webhook`. Forward signed requests to `POST /webhooks/gitee` or `POST /webhooks/github`. The listener defaults to `127.0.0.1:18790`. An empty secret rejects that provider's requests.

From the root of the **target Git repository** with at least one commit, run the following command and leave it running.

```sh
keeper start --workspace . --mode observe
```

The default `observe` mode logs inferred signals. Authorized commands, direct mentions and subscribed follow-ups can still trigger work. Use `auto` to route inferred signals too, or `off` to drop new events at the policy gate.

### 4. Inspect and manage tickets

In another activated terminal, use the same repository and configuration. Ask the bot in Feishu to `/fix` a reproducible problem or prepare an `/issue` draft. Mention the bot in group chats by default.

```sh
keeper status --workspace . --json
keeper tickets list --workspace .
keeper tickets show T-12345678 --workspace . --json
```

Replace `T-12345678` with the ID from the list. Choose an action based on the ticket's state.

| When | Command |
| --- | --- |
| You have reviewed a `candidate_ready` patch or draft and want to deliver it | `keeper tickets approve T-12345678 --workspace .` |
| Work is no longer needed on an open or active ticket | `keeper tickets cancel T-12345678 --workspace .` |
| A ticket is `blocked`, `verification_failed` or `interrupted_recoverable` | `keeper tickets resume T-12345678 --workspace . --guidance "Check empty input"` |

The running service picks up resumed tickets. For remote PRs, publish the reviewed changes to the head branch first (default `keeper/<ticket_id>`). Keeper does not push or merge it.

`keeper status` reads configuration and persisted counts. Use `GET /health` on the enabled webhook listener for live service state. Run `keeper tracing` to open the local trace viewer with Node.js 22 or newer.

Without an override the service uses `~/.keeper/workspace`. With `--workspace .` it writes `keeper.db` and `orchestrator/` in the current directory. Keep the database, its sidecar files and runtime artifacts out of commits.

## Reproduce the offline benchmark

From the Keeper source root with the environment active, run the full suite without credentials.

```sh
python -m benchmarks.keeperbench.packs.orchestrator.experiments --output .keeper/evidence/keeperbench-orchestrator/report.json
python -m benchmarks.keeperbench.packs.orchestrator.e2e_comparison --output .keeper/evidence/keeperbench-orchestrator/e2e-comparison.json
```

The first command checks four experiments and includes `e2e_architecture_comparison` in `all_passed`. In the separate subscription experiment, 20 threads with five follow-ups each require **120 Router calls** with per-message routing and **20** with bypass.

The second command runs the four-arm comparison alone. Inspect `arms` for six interleaved scenarios across a single session, routing every event, simulated legacy bypass and full Keeper. Both commands accept `--quick`. The models and Forge are scripted, while Git worktrees and local tests are real. These offline results cannot establish production SLAs or live model quality.

[Experiment design](benchmarks/keeperbench/README.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Apache-2.0](LICENSE) · [Third-party notices](NOTICES.md)
