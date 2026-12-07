# groundhog-agency

> [!NOTE]
> **Archived:** This repository has been retired and archived. Development has stopped and no further updates or releases are planned.

A standalone, runtime-neutral autonomous software-agency harness for Groundhog.

It runs with plain `git` and `gh` using Python 3.9+ stdlib only (no external runtime dependencies). When [Groundhog](https://github.com/gofastercloud/groundhog) is installed, it uses Groundhog's `agent-git` and `agent-gh` GitHub App broker and offline `agent-box` containers.

```
/agency-research <topic> -> parallel read-only web + codebase brief (primary-source citations)
/agency-architect [path] -> git-churn hotspots -> module-depth refactor candidates for /agency-spec
/agency-spec <idea>      -> consults ~/.agency-kb -> grills -> spec issue + vertical-slice tickets
/agency-next [N]         -> streaming DAG pool -> .ws/t-<N> implementer (+ agency-frontend-design) -> precheck -> reviewer -> PR
/agency-next-all [max]   -> streaming DAG worker pool (concurrency 4-6) draining ready tickets
/agency-full-auto <idea> -> opt-in one-shot: research -> spec -> tickets -> /agency-next-all -> /agency-retro
/agency-retro            -> distils patterns, libraries & pitfalls into ~/.agency-kb (BM25 search)
/agency-handoff          -> STATUS.md (<=40 lines) -> automatic context handoff (agency-ops handoff)
```

See [USAGE.md](USAGE.md) for the full guide and [SECURITY.md](SECURITY.md) for the security model.

## Standalone quickstart (no Groundhog required)

```bash
git clone https://github.com/gofastercloud/groundhog-agency.git ~/groundhog-agency
python3 ~/groundhog-agency/install.py --link-skills --link-bin
python3 ~/groundhog-agency/install.py /path/to/your/repo --ship
```

- `--link-skills` installs prefixed `agency-*` skill copies (with a `.groundhog-agency` marker) into `~/.gemini/config/skills` and `~/.agents/skills`, and removes legacy links from `~/.codex/skills` and `~/.gemini/antigravity/skills`, so personal copies never shadow repo-pinned skills. Re-run `--link-skills` to update after pulling.
- `--link-bin` installs `~/.local/bin/` wrappers (`agency-ops`, `agency-kb`, `agency-gtq`, `agency-board`, `agency-install`) pointing at `harness/tools/` and `install.py`, preferring repo-local `.agents/` scripts when invoked inside an onboarded repository.
- `--ship` stages and commits only files written or managed by the installer (never `git add -A`), detects the repository's default branch from `origin/HEAD` (falling back to `main`), and opens a draft PR in standalone mode.
- `--migrate-workspaces` removes legacy `.worktrees/`, `.agency/wt/`, and host worktrees, prunes merged or squash-merged `agent/*`, `workflow-self-*`, and `subagent-*` branches, adds `.ws/` to `.git/info/exclude`, and registers the repository in `~/.agency/repos.json` and `~/.agency/board.db` (supports `--dry-run` and `--offline`).

## With Groundhog (hardened workstation and scoped GitHub App)

```nu
# In your Groundhog repo (enable agency_enabled: true and agent_git_enabled: true in custom/config.yml):
./groundhog ansible --tags "dev-tools,agent-git,agency"
agency-install /path/to/your/repo --required-check verify --ship
```

Pass `--required-check <CI check>` (repeatable, matching a job such as `verify` in `.github/workflows/verify.yml`) on `autonomous` broker repositories so `install.py` turns on `allow_auto_merge`. That lets `/agency-next` and `/agency-next-all` queue `agent-gh pr merge --squash --auto --delete-branch` without prompting.

## Skills (10 included)

| Skill | Purpose |
|---|---|
| `/agency-spec <idea>` | Consults `~/.agency-kb`, grills requirements, creates a `spec` issue and small vertical-slice tickets, and links them via comment (user-invoked only: `disable-model-invocation: true`). |
| `/agency-next [N]` | Syncs `main` (and updates `~/.agency/board.db`), runs `.agents/workflows/next_batch.py` (`concurrency` default `2`, max `3`), claims disjoint tickets, provisions git-free `.ws/t-<N>` CoW workspaces (`workspace.py` / `agency-ops ws create`), packs context (`repomap.py pack`), runs a VCS-blind `implementer`, gates on zero-token `precheck.py --ws`, runs a fresh-context VCS-blind `reviewer`, and ships serially via `agency-ops ship --ws` (`createCommitOnBranch` server-signed GitHub API commits via `agent-gh`, with HTTPS `git-fallback` for large or binary changes or standalone `gh`). |
| `/agency-next-all [max]` | Drains the `ready-for-agent` backlog with the streaming DAG worker pool (`concurrency` default `4`, max `6`, dynamic unblocking) until empty, blocked, or capped (`next_batch.py` with `run_all: true`). |
| `/agency-full-auto <idea>` | Opt-in, user-invoked one-shot pipeline (`disable-model-invocation: true`): KB and `scout`, spec and tickets, `/agency-next-all`, then `/agency-retro`. |
| `/agency-architect [path]` | Surveys git-churn hotspots for shallow modules and deepening refactor candidates via `.agents/workflows/architect_audit.py` (read-only; user-invoked only: `disable-model-invocation: true`). |
| `agency-frontend-design` | Anti-slop UI, typography, layout, and desktop plus mobile screenshot verification rules (auto-applied on UI, styling, and rendered-media tickets). |
| `/agency-humanizer` | Rewrites AI-sounding prose to remove common AI writing tells while keeping the original meaning (vendored from [blader/humanizer](https://github.com/blader/humanizer), MIT). |
| `/agency-research <question>` | Budgeted parallel primary-source research using `researcher` and `scout`, with straggler cancellation (`.agents/workflows/research_batch.py`). |
| `/agency-retro [scope]` | Distils PRs and `.agency/verdicts.csv` into `~/.agency-kb/` notes via `agency-kb add` and checks `agency-gtq metrics`. |
| `/agency-handoff` | Rewrites `STATUS.md` (<=40 lines) and triggers automatic context handoff via `agency-ops handoff` (`ConversationService/CreateConversation`). |

## Allowlist-friendly CLI wrappers

When invoking Groundhog or agency tools inside an agent session, run bare, standalone wrappers (`agent-git`, `agent-gh`, `agency-ops`, `agency-kb`, `agency-gtq`, `agency-board`, `agency-install`, and `make verify`) with no pipes, `&&` chains, inline `VAR=` prefixes, or full paths. That keeps tool-approval prefix matching active and avoids unnecessary prompts. See [USAGE.md](USAGE.md#3-allowlist-friendly-cli-wrappers) for examples.

## What is included

| Component | Source and installed path | Purpose |
|---|---|---|
| Core prompts, roles, and skills | `harness/core/{orchestrator.md,roles,skills}` to `.agents/{orchestrator.md,roles,skills}`; `harness/templates/` to `AGENTS.md`, `STATUS.md`, `.github/` | 10 `agency-*` skills, 4 roles (`implementer` and `reviewer` VCS-blind inside `.ws/t-<N>`, `scout`, `researcher`), and a compact `AGENTS.md` workflow block. |
| Runtime-neutral tools (`harness/tools/`) | `harness/tools/{guards,kb,gtq,board,board_ui,ops,workspace,precheck,repomap,trim}.py` to `.agents/*.py` | Shared `guards.py` safety rules, `gtq.py` (`verdict`/`metrics`), `kb.py`, `board.py`, `board_ui.py`, `ops.py`, `workspace.py`, `precheck.py`, `repomap.py`, and `trim.py`. |
| Host runtime adapter (`harness/runtime/`) | `harness/runtime/{env.py,hooks.py,hooks.json,plugins.py,workflows/*.tmpl}` to `.agents/{env.py,hooks.py,hooks.json,plugins.py,workflows/*.py}` | Host env and path isolation (`env.py`), fail-closed `hooks.py` (`PreToolUse`, `PostToolUse`, `PreInvocation` turn and context guards), Turn-1 plugin scoping (`plugins.py`), and streaming DAG `run_workflow` scripts (`next_batch.py`, `research_batch.py`, `architect_audit.py`). |
| CoW workspaces and orchestration | `workspace.py`, `ops.py`, `precheck.py`, `repomap.py`, `trim.py` (`agency-ops`) | Git-free `.ws/t-<N>` CoW workspaces (APFS `cp -c -R`, Linux `--reflink=auto`, or stdlib fallback), `sync` (`--all`), `pick`, `claim`, `ship --ws` (GraphQL `createCommitOnBranch` with HTTPS fallback), `ws`, `board`, `watch`, `digest`, `handoff`, zero-token `precheck.py --ws`, AST `repomap.py`, and output `trim.py`. |
| Multi-project Kanban board | `board.py`, `board_ui.py` (`agency-board` / `agency-ops board`) | Central SQLite ledger (`~/.agency/board.db`, WAL mode) and `~/.agency/repos.json` behind `agency-board` (`cli`, `up`/`down`/`restart`/`status`/`sync`) and `agency-ops board` (`--cli` summary and `--serve` loopback `127.0.0.1:8765` web UI). |
| Second-brain KB | `kb.py` (`agency-kb`) | Offline Okapi BM25 search across `~/.agency-kb/` Markdown notes (`pattern`, `library`, `pitfall`, `retro`). |
| Factory metrics | `gtq.py` (`agency-gtq`) | `verdict` and `metrics` CLI for first-pass reviewer rate, retry recovery, escalations, and hook character savings (`.agency/verdicts.csv` and `.agency/events.jsonl`). |
| CI verification | `.github/workflows/verify.yml` | Runs `ruff format --check .`, `ruff check .`, `pyright`, and `pytest` (`verify` job) for CI and gated auto-merge. |
| Security documentation | [SECURITY.md](SECURITY.md) | `guards.py` and `hooks.py` fail-closed hooks, `precheck.py`, GitHub App broker vs standalone risk, offline `agent-box`, rulesets, and prompt-injection boundaries. |

## Develop

```bash
uv sync && make verify    # ruff format, ruff check, pyright, pytest
```

MIT licensed. See [LICENSE](LICENSE).
