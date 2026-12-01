# groundhog-agency

A minimal, **standalone**, vendor-agnostic, cost-aware autonomous software-agency harness for **Claude Code**, **Antigravity**, and **Codex**.

Works out of the box with plain `git` + `gh` (Python 3.9+ stdlib only, zero external runtime dependencies), and seamlessly upgrades to [Groundhog](https://github.com/gofastercloud/groundhog)'s `agent-git`/`agent-gh` GitHub App broker and offline `agent-box` containers when installed.

```
/research <topic> → parallel read-only web + codebase brief (primary-source citations)
/architect [path] → git-churn hotspots → module-depth refactor candidates for /spec
/spec <idea>      → consults ~/.agency-kb → grills → spec issue + vertical-slice tickets
/next / /next-all → implementer (+ /frontend-design on UI) → precheck → reviewer → PR
/full-auto <idea> → opt-in one-shot: research → spec → tickets → /next-all → /retro
/retro            → distils patterns, libraries & pitfalls into ~/.agency-kb (BM25 search)
/handoff          → STATUS.md (≤40 lines) → auto-handoff (Antigravity) / start fresh
```

See **[USAGE.md](USAGE.md)** for the complete guide and **[SECURITY.md](SECURITY.md)** for the layered security model.

## Standalone Quickstart (no Groundhog required)

```bash
git clone https://github.com/gofastercloud/groundhog-agency.git ~/groundhog-agency
python3 ~/groundhog-agency/install.py --link-skills
python3 ~/groundhog-agency/install.py /path/to/your/repo --ship
```

- `--link-skills` installs prefixed `agency-*` skill copies (with a `.groundhog-agency` marker) into `~/.claude/skills` (Claude Code), `~/.gemini/config/skills` (Antigravity), and `~/.agents/skills` (Codex) — while cleaning up legacy links from `~/.codex/skills` and `~/.gemini/antigravity/skills` — so personal copies never shadow repo-pinned skills. Re-run `--link-skills` to update after pulling.
- `--ship` selectively stages and commits **only** files written or managed by the installer (never `git add -A`), auto-detects the repository's default branch from `origin/HEAD` (falling back to `main`), and opens a draft PR when running standalone.
- `--migrate-workspaces` safely cleans up legacy `.worktrees/`, `.agency/wt/`, and Antigravity worktrees, prunes merged/squash-merged `agent/*` and `workflow-self-*` branches, adds `.ws/` to `.git/info/exclude`, and registers the repository in `~/.agency/repos.json` and `~/.agency/board.db` (supports `--dry-run` and `--offline`).

## With Groundhog (hardened workstation + scoped GitHub App)

```nu
# In your Groundhog repo (enable agency_enabled: true and agent_git_enabled: true in custom/config.yml):
./groundhog ansible --tags "dev-tools,agent-git,agency"
agency-install /path/to/your/repo --required-check verify --ship
```

Pass `--required-check <CI check>` (repeatable — matching e.g. `.github/workflows/verify.yml`'s `verify` job) on `autonomous` broker repositories so `install.py` turns on `allow_auto_merge` and writes narrow trailing-wildcard `AUTONOMOUS_ALLOW` rules, letting `/next` queue `agent-gh pr merge --squash --auto --delete-branch` without prompting.

## Skills (9 included)

| Skill | Purpose |
|---|---|
| `/spec <idea>` | Consults `~/.agency-kb`, grills requirements, creates a `spec` issue + small vertical-slice tickets, and links them via comment (user-invoked only: `disable-model-invocation` + Codex `allow_implicit_invocation: false`) |
| `/next [N]` | Syncs `main` (and updates `~/.agency/board.db`), claims up to `N` (default 2, max 3) disjoint tickets, provisions git-free `.ws/t-<N>` CoW workspaces (`workspace.py` / `agency-ops ws create`), packs context (`repomap.py pack`) → VCS-blind `implementer` → zero-token `precheck.py --ws` gate → fresh-context VCS-blind `reviewer` → `agency-ops ship --ws` (`createCommitOnBranch` server-signed GitHub API commits via `agent-gh`, with HTTPS `git-fallback` for large/binary changes or standalone `gh`) (`run_workflow` `.agents/workflows/next_batch.py` on Antigravity; `agency-ops` on Claude/Codex) |
| `/next-all [max]` | Drains the `ready-for-agent` backlog batch-by-batch until empty, blocked, or capped (`next_batch.py` with `run_all: true` on Antigravity) |
| `/full-auto <idea>` | Opt-in, user-invoked one-shot pipeline (`disable-model-invocation` + Codex `allow_implicit_invocation: false`): KB + `scout` → spec + tickets → `/next-all` → `/retro` |
| `/architect [path]` | Surveys git-churn hotspots for shallow modules and deepening refactor candidates via `.agents/workflows/architect_audit.py` on Antigravity (read-only; user-invoked only: `disable-model-invocation` + Codex `allow_implicit_invocation: false`) |
| `/frontend-design <brief>` | Vendor-agnostic anti-slop UI, typography, layout, and desktop + mobile screenshot verification rules (Google DeepMind `demolab`-derived; **auto-applied** on UI tickets) |
| `/research <question>` | Budgeted parallel primary-source research using `researcher` (`WebSearch`/`WebFetch`, read-only) and `scout`, with straggler cancellation (`research_batch.py` on Antigravity) |
| `/retro [scope]` | Distils PRs and `.agency/verdicts.csv` into `~/.agency-kb/` notes and suggests `AGENTS.md` updates |
| `/handoff` | Rewrites `STATUS.md` (≤40 lines), records daily spend, and triggers invisible Antigravity auto-handoff via `agency-ops handoff` (`ConversationService/CreateConversation`) |

## Allowlist-Friendly CLI Wrappers

When invoking Groundhog or agency tools inside an agent session, run bare, standalone wrappers — `agent-git`, `agent-gh`, `agency-ops`, `agency-kb`, `agency-gtq`, `agency-install`, and `make verify` — with **no pipes, `&&` chains, inline `VAR=` prefixes, or full paths** so tool-approval prefix matching stays active and avoids unnecessary prompts. See [USAGE.md](USAGE.md#3-allowlist-friendly-cli-wrappers) for examples.

## What's Included

| Component | Path | Purpose |
|---|---|---|
| **Vendor-agnostic core** | `.agents/{orchestrator.md,roles,skills,hooks.json}`, `.agents/{kb,gtq,board,board_ui,ops,workspace,precheck,repomap,trim,agy_hooks,agy_plugins}.py`, `.agents/workflows/{next_batch,research_batch,architect_audit}.py`, `AGENTS.md` | Shared 9 skills (plus Codex `agents/openai.yaml` metadata covering the 3 user-invoked skills: `spec`, `full-auto`, `architect`), 4 roles (`implementer` & `reviewer` VCS-blind inside `.ws/t-<N>`, `scout`, `researcher`), Antigravity hooks (`agy_hooks.py` with subagent git-mutation guards) + `run_workflow` scripts, and CLI/gate tools |
| **Claude Code adapter** | `.claude/{agents,skills,settings.json,groundhog-agency.md}`, `.claude/hooks/{gtq,dash,kb,board,board_ui,ops,workspace,precheck,repomap,trim}.py`, `CLAUDE.md` (`@AGENTS.md`) | Cost controls, OS Seatbelt sandbox, fail-closed `pretool` + VCS-blind git-mutation guard, 90% usage stop, and spend ledger (retains legacy `.claude/groupthinq.md` / `groupthinQ` fallbacks) |
| **CoW workspaces & ops** | `.agents/workspace.py`, `.agents/{ops,precheck,repomap,trim}.py` / `.claude/hooks/{workspace,ops,precheck,repomap,trim}.py` (`agency-ops`) | Git-free `.ws/t-<N>` CoW workspaces (APFS `cp -c -R` / Linux `--reflink=auto` / stdlib fallback), `sync` (`--all`), `pick`, `claim`, `ship` (`--ws` GraphQL `createCommitOnBranch` + HTTPS fallback), `ws`, `board`, `watch`, `digest`, `handoff`, zero-token `precheck.py --ws`, AST `repomap.py`, and output `trim.py` |
| **Multi-project Kanban** | `.agents/board.py`, `.agents/board_ui.py` / `.claude/hooks/{board,board_ui}.py` (`agency-ops board`) | Central SQLite ledger (`~/.agency/board.db`, WAL mode) + `~/.agency/repos.json` powering `agency-ops board` (`--cli` terminal summary and `--serve` loopback `127.0.0.1:8765` web UI) |
| **Second-brain KB** | `.agents/kb.py` / `.claude/hooks/kb.py` (`agency-kb`) | Offline Okapi BM25 search across `~/.agency-kb/` Markdown notes (`pattern`, `library`, `pitfall`, `retro`) |
| **Factory metrics** | `.agents/gtq.py` / `.claude/hooks/gtq.py` (`agency-gtq`) | `verdict`, `metrics`, and `report`: first-pass reviewer rate, retry recovery, escalations, and cost per ticket |
| **Live dashboard** | `.claude/hooks/dash.py up` (`agency-dash`) | tmux split with Claude Code or Codex alongside usage bars, tickets, agents, worktrees, and spend |
| **CI verification** | `.github/workflows/verify.yml` | Runs `ruff format --check .`, `ruff check .`, `pyright`, and `pytest` (`verify` job) for CI + gated auto-merge |
| **Security documentation** | [SECURITY.md](SECURITY.md) | Sandbox, `gtq.py`/`agy_hooks.py` hooks, `precheck.py`, GitHub App broker vs standalone risk, `agent-box`, rulesets, and prompt-injection boundaries |

## Develop

```bash
uv sync && make verify    # ruff format, ruff check, pyright, pytest
```

MIT licensed — see [LICENSE](LICENSE).
