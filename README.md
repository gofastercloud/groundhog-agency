# groundhog-agency

A minimal, **standalone**, runtime-neutral autonomous software-agency harness for **Groundhog**.

Works out of the box with plain `git` + `gh` (Python 3.9+ stdlib only, zero external runtime dependencies), and seamlessly upgrades to [Groundhog](https://github.com/gofastercloud/groundhog)'s `agent-git`/`agent-gh` GitHub App broker and offline `agent-box` containers when installed.

```
/agency-research <topic> → parallel read-only web + codebase brief (primary-source citations)
/agency-architect [path] → git-churn hotspots → module-depth refactor candidates for /agency-spec
/agency-spec <idea>      → consults ~/.agency-kb → grills → spec issue + vertical-slice tickets
/agency-next [N]         → streaming DAG pool → .ws/t-<N> implementer (+ agency-frontend-design) → precheck → reviewer → PR
/agency-next-all [max]   → streaming DAG worker pool (concurrency 4–6) draining ready tickets
/agency-full-auto <idea> → opt-in one-shot: research → spec → tickets → /agency-next-all → /agency-retro
/agency-retro            → distils patterns, libraries & pitfalls into ~/.agency-kb (BM25 search)
/agency-handoff          → STATUS.md (≤40 lines) → automatic context handoff (agency-ops handoff)
```

See **[USAGE.md](USAGE.md)** for the complete guide and **[SECURITY.md](SECURITY.md)** for the layered security model.

## Standalone Quickstart (no Groundhog required)

```bash
git clone https://github.com/gofastercloud/groundhog-agency.git ~/groundhog-agency
python3 ~/groundhog-agency/install.py --link-skills --link-bin
python3 ~/groundhog-agency/install.py /path/to/your/repo --ship
```

- `--link-skills` installs prefixed `agency-*` skill copies (with a `.groundhog-agency` marker) into `~/.gemini/config/skills` and `~/.agents/skills` — while cleaning up legacy links from `~/.codex/skills` and `~/.gemini/antigravity/skills` — so personal copies never shadow repo-pinned skills. Re-run `--link-skills` to update after pulling.
- `--link-bin` installs `~/.local/bin/` wrappers (`agency-ops`, `agency-kb`, `agency-gtq`, `agency-board`, `agency-install`) pointing at `harness/tools/` and `install.py` (preferring repo-local `.agents/` scripts when inside an onboarded repository).
- `--ship` selectively stages and commits **only** files written or managed by the installer (never `git add -A`), auto-detects the repository's default branch from `origin/HEAD` (falling back to `main`), and opens a draft PR when running standalone.
- `--migrate-workspaces` safely cleans up legacy `.worktrees/`, `.agency/wt/`, and host worktrees, prunes merged/squash-merged `agent/*`, `workflow-self-*`, and `subagent-*` branches, adds `.ws/` to `.git/info/exclude`, and registers the repository in `~/.agency/repos.json` and `~/.agency/board.db` (supports `--dry-run` and `--offline`).

## With Groundhog (hardened workstation + scoped GitHub App)

```nu
# In your Groundhog repo (enable agency_enabled: true and agent_git_enabled: true in custom/config.yml):
./groundhog ansible --tags "dev-tools,agent-git,agency"
agency-install /path/to/your/repo --required-check verify --ship
```

Pass `--required-check <CI check>` (repeatable — matching e.g. `.github/workflows/verify.yml`'s `verify` job) on `autonomous` broker repositories so `install.py` turns on `allow_auto_merge`, letting `/agency-next` and `/agency-next-all` queue `agent-gh pr merge --squash --auto --delete-branch` without prompting.

## Skills (10 included)

| Skill | Purpose |
|---|---|
| `/agency-spec <idea>` | Consults `~/.agency-kb`, grills requirements, creates a `spec` issue + small vertical-slice tickets, and links them via comment (user-invoked only: `disable-model-invocation: true`) |
| `/agency-next [N]` | Syncs `main` (and updates `~/.agency/board.db`), runs `.agents/workflows/next_batch.py` (`concurrency` default `2`, max `3`) → claims disjoint tickets → provisions git-free `.ws/t-<N>` CoW workspaces (`workspace.py` / `agency-ops ws create`) → packs context (`repomap.py pack`) → VCS-blind `implementer` → zero-token `precheck.py --ws` gate → fresh-context VCS-blind `reviewer` → serial `agency-ops ship --ws` (`createCommitOnBranch` server-signed GitHub API commits via `agent-gh`, with HTTPS `git-fallback` for large/binary changes or standalone `gh`) |
| `/agency-next-all [max]` | Drains the `ready-for-agent` backlog using the streaming DAG worker pool (`concurrency` default `4`, max `6`, dynamic unblocking) until empty, blocked, or capped (`next_batch.py` with `run_all: true`) |
| `/agency-full-auto <idea>` | Opt-in, user-invoked one-shot pipeline (`disable-model-invocation: true`): KB + `scout` → spec + tickets → `/agency-next-all` → `/agency-retro` |
| `/agency-architect [path]` | Surveys git-churn hotspots for shallow modules and deepening refactor candidates via `.agents/workflows/architect_audit.py` (read-only; user-invoked only: `disable-model-invocation: true`) |
| `agency-frontend-design` | Anti-slop UI, typography, layout, and desktop + mobile screenshot verification rules (**auto-applied** on UI, styling, and rendered-media tickets) |
| `/agency-humanizer` | Rewrites AI-sounding prose to remove common AI writing tells while preserving meaning (vendored from [blader/humanizer](https://github.com/blader/humanizer), MIT) |
| `/agency-research <question>` | Budgeted parallel primary-source research using `researcher` and `scout`, with straggler cancellation (`.agents/workflows/research_batch.py`) |
| `/agency-retro [scope]` | Distils PRs and `.agency/verdicts.csv` into `~/.agency-kb/` notes via `agency-kb add` and checks `agency-gtq metrics` |
| `/agency-handoff` | Rewrites `STATUS.md` (≤40 lines) and triggers invisible automatic context handoff via `agency-ops handoff` (`ConversationService/CreateConversation`) |

## Allowlist-Friendly CLI Wrappers

When invoking Groundhog or agency tools inside an agent session, run bare, standalone wrappers — `agent-git`, `agent-gh`, `agency-ops`, `agency-kb`, `agency-gtq`, `agency-board`, `agency-install`, and `make verify` — with **no pipes, `&&` chains, inline `VAR=` prefixes, or full paths** so tool-approval prefix matching stays active and avoids unnecessary prompts. See [USAGE.md](USAGE.md#3-allowlist-friendly-cli-wrappers) for examples.

## What's Included

| Component | Source → Installed Path | Purpose |
|---|---|---|
| **Core prompts, roles & skills** | `harness/core/{orchestrator.md,roles,skills}` → `.agents/{orchestrator.md,roles,skills}`, `harness/templates/` → `AGENTS.md`, `STATUS.md`, `.github/` | Shared 10 `agency-*` skills, 4 roles (`implementer` & `reviewer` VCS-blind inside `.ws/t-<N>`, `scout`, `researcher`), and compact `AGENTS.md` workflow block |
| **Runtime-neutral tools (`harness/tools/`)** | `harness/tools/{guards,kb,gtq,board,board_ui,ops,workspace,precheck,repomap,trim}.py` → `.agents/*.py` | Shared `guards.py` safety rules, slim `gtq.py` (`verdict`/`metrics`), `kb.py`, `board.py`, `board_ui.py`, `ops.py`, `workspace.py`, `precheck.py`, `repomap.py`, and `trim.py` |
| **Host runtime adapter (`harness/runtime/`)** | `harness/runtime/{env.py,hooks.py,hooks.json,plugins.py,workflows/*.tmpl}` → `.agents/{env.py,hooks.py,hooks.json,plugins.py,workflows/*.py}` | Host env/path isolation (`env.py`), fail-closed `hooks.py` (`PreToolUse`, `PostToolUse`, `PreInvocation` turn/context guards), Turn-1 plugin scoping (`plugins.py`), and streaming DAG `run_workflow` scripts (`next_batch.py`, `research_batch.py`, `architect_audit.py`) |
| **CoW workspaces & orchestration** | `workspace.py`, `ops.py`, `precheck.py`, `repomap.py`, `trim.py` (`agency-ops`) | Git-free `.ws/t-<N>` CoW workspaces (APFS `cp -c -R` / Linux `--reflink=auto` / stdlib fallback), `sync` (`--all`), `pick`, `claim`, `ship --ws` (GraphQL `createCommitOnBranch` + HTTPS fallback), `ws`, `board`, `watch`, `digest`, `handoff`, zero-token `precheck.py --ws`, AST `repomap.py`, and output `trim.py` |
| **Multi-project Kanban board** | `board.py`, `board_ui.py` (`agency-board` / `agency-ops board`) | Central SQLite ledger (`~/.agency/board.db`, WAL mode) + `~/.agency/repos.json` powering `agency-board` (`cli`, `up`/`down`/`restart`/`status`/`sync`) and `agency-ops board` (`--cli` summary and `--serve` loopback `127.0.0.1:8765` web UI) |
| **Second-brain KB** | `kb.py` (`agency-kb`) | Offline Okapi BM25 search across `~/.agency-kb/` Markdown notes (`pattern`, `library`, `pitfall`, `retro`) |
| **Factory metrics** | `gtq.py` (`agency-gtq`) | Slim `verdict` and `metrics` CLI: first-pass reviewer rate, retry recovery, escalations, and hook character savings (`.agency/verdicts.csv` + `.agency/events.jsonl`) |
| **CI verification** | `.github/workflows/verify.yml` | Runs `ruff format --check .`, `ruff check .`, `pyright`, and `pytest` (`verify` job) for CI + gated auto-merge |
| **Security documentation** | [SECURITY.md](SECURITY.md) | `guards.py` + `hooks.py` fail-closed hooks, `precheck.py`, GitHub App broker vs standalone risk, offline `agent-box`, rulesets, and prompt-injection boundaries |

## Develop

```bash
uv sync && make verify    # ruff format, ruff check, pyright, pytest
```

MIT licensed — see [LICENSE](LICENSE).
