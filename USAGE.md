# groundhog-agency — Complete Usage Guide

`groundhog-agency` works **standalone on any macOS or Linux machine** (only Python 3.9+, `git`, and `gh` required) and optionally upgrades to **Groundhog**'s scoped GitHub App broker (`agent-git`/`agent-gh`) and offline `agent-box` containers when present.

For the full layered security architecture — `guards.py` + `hooks.py` fail-closed hooks, GitHub App broker vs standalone `gh` residual risk, offline `agent-box`, Branch Rulesets, and prompt-injection boundaries — see **[SECURITY.md](SECURITY.md)**.

---

## 1. Installation

### Standalone (no Groundhog required)

```bash
git clone https://github.com/gofastercloud/groundhog-agency.git ~/groundhog-agency

# Optional: install personal agency-* skill copies and ~/.local/bin/agency-* wrappers
python3 ~/groundhog-agency/install.py --link-skills --link-bin

# Onboard a target repository (writes .agents/ harness, checks readiness, creates labels & ruleset, ships PR)
python3 ~/groundhog-agency/install.py /path/to/your/repo --ship
```

- `--link-skills` installs prefixed `agency-<name>` **copies** (with `name: agency-<name>` in `SKILL.md` and a `.groundhog-agency` marker) into `~/.gemini/config/skills` and `~/.agents/skills`. Using prefixed copies ensures personal skills never shadow a repository's own custom skills and a `git pull` does not silently alter active skills (re-run `--link-skills` to update). It refuses to replace an existing real directory, foreign symlink, or traverse a symlinked parent, and removes legacy symlinks left by earlier versions in `~/.codex/skills` and `~/.gemini/antigravity/skills`.
- `--link-bin` installs executable `~/.local/bin/` wrappers (`agency-ops`, `agency-kb`, `agency-gtq`, `agency-board`, `agency-install`) pointing at `harness/tools/` and `install.py` (automatically preferring repo-local `.agents/` scripts when invoked inside an onboarded repository).
- `--ship` creates `agent/setup/groundhog-agency`, **selectively stages and commits only the files written or managed by the installer** (never `git add -A`, leaving unrelated dirty or untracked files untouched), and auto-detects the repository's default branch from `origin/HEAD` (falling back to `main`).
- In standalone mode (`git` + `gh` with your personal login), `--ship` automatically enforces `human-review` mode and opens a **draft PR** for human review and merge (see [SECURITY.md](SECURITY.md#3-groundhog-broker-vs-standalone-gh-mode)).

### With Groundhog (recommended hardened setup)

Enable `agent_git_enabled: true` and `agency_enabled: true` in Groundhog's `custom/config.yml`, then run:

```nu
./groundhog ansible --tags "dev-tools,agent-git,agency"
agency-install /path/to/your/repo --required-check verify --ship
```

With Groundhog installed, `agency-install` automatically uses `agent-git`/`agent-gh` (1-hour single-repo GitHub App tokens + dedicated signing-only SSH key), detects `autonomous` vs `human-review` repo policies, backs `~/.agency-kb` in `custom/agency-kb/` for cross-Mac sync, and `implementer`/`reviewer` default to offline `agent-box` containers. Passing `--required-check <CI check>` (e.g. `verify` from `.github/workflows/verify.yml`) on an `autonomous` broker repo turns on `allow_auto_merge` so `/agency-next` and `/agency-next-all` can queue `agent-gh pr merge --squash --auto --delete-branch` without prompting.

---

## 2. Harness Layout & Core Workflow (All 10 `agency-*` Skills)

`install.py` installs the repository harness into `.agents/` from three clean source layers in this repository:

- **`harness/core/`** → `.agents/{orchestrator.md,roles/,skills/}` (`implementer`, `reviewer`, `scout`, `researcher` + 10 `agency-*` skills).
- **`harness/tools/`** → `.agents/{guards,kb,gtq,board,board_ui,ops,workspace,precheck,repomap,trim}.py` (runtime-neutral stdlib CLI and gate tools).
- **`harness/runtime/`** → `.agents/{env,hooks,plugins}.py`, `.agents/hooks.json`, and `.agents/workflows/{next_batch,research_batch,architect_audit}.py` (host env isolation, fail-closed hooks, Turn-1 plugin scoping, and `run_workflow` scripts).

| Skill | What it does |
|---|---|
| `/agency-spec <idea>` | Consults `~/.agency-kb` for past patterns and pitfalls, grills you (≤10 Qs via `ask_question` / `/grill-me`), creates a `spec` issue + small vertical-slice tickets (`S`/`M`, acceptance criteria, expected files, blockers), and links all tickets from the spec issue via `agent-gh issue comment` (`disable-model-invocation: true`). |
| `/agency-next [N]` | Runs `.agents/workflows/next_batch.py` (`concurrency` default `2`, max `3`): syncs `main` (updating `~/.agency/board.db`), checks open `agent-authored` PRs for failed CI, claims disjoint `ready-for-agent` tickets authored by the trusted maintainer → provisions git-free `.ws/t-<N>` CoW workspaces (`agency-ops ws create <N>`) → packs ticket context (`repomap.py pack`) → spawns VCS-blind `implementer`s inside `.ws/t-<N>` → runs deterministic `precheck.py --ws` gate → fresh-context VCS-blind `reviewer` grades each diff → records `agency-gtq verdict` → serial `agency-ops ship <N> --ws .ws/t-<N>` (`createCommitOnBranch` server-signed GitHub API commits via `agent-gh`, or HTTPS `git-fallback`) and cleans `.ws/t-<N>`. |
| `/agency-next-all [max]` | Runs `.agents/workflows/next_batch.py` (`run_all: true`) as an `asyncio` **streaming DAG worker pool** (`concurrency` default `4`, configurable **4–6**, `total_max` default `10`), dynamically scheduling newly unblocked disjoint tickets as slots open rather than waiting on batch barriers, until the backlog is drained, a blocker or 3-PR human-review cap is hit, or context limits trigger. |
| `/agency-full-auto <idea>` | Opt-in one-shot mode (`disable-model-invocation: true`, pair with `/goal`): consults KB + scouts repo, writes spec + `ready-for-agent` tickets without pausing, links tickets via `agent-gh issue comment`, drains them via `/agency-next-all`, and finishes with `/agency-retro`. |
| `/agency-architect [path]` | Surveys git-churn hotspots via `.agents/workflows/architect_audit.py` to find shallow modules, leaky abstractions, and deepening refactor candidates (never edits code directly; `disable-model-invocation: true`). |
| `agency-frontend-design` | Anti-slop UI, typography, layout, and mandatory desktop + mobile `/browser` screenshot self-verification rules (**mandatory and auto-applied** on every UI, styling, or rendered-media ticket). |
| `/agency-humanizer` | Rewrites AI-sounding prose to remove AI writing tells while preserving facts and voice (vendored from [blader/humanizer](https://github.com/blader/humanizer), MIT). |
| `/agency-research <question>` | Budgeted (8–12 lookups/track) parallel primary-source research via `.agents/workflows/research_batch.py` using `researcher` and `scout`, with straggler cancellation before `/agency-spec`. |
| `/agency-retro [scope]` | Reviews recent PRs and `.agency/verdicts.csv`, checks `agency-gtq metrics`, distils reusable patterns, library notes, and pitfalls into `~/.agency-kb/` via `agency-kb add`, and proposes `AGENTS.md` updates. |
| `/agency-handoff` | Rewrites `STATUS.md` (≤40 lines) and spawns a fresh continuation session invisibly via `agency-ops handoff` (`ConversationService/CreateConversation`). |

### Reviewer & Visual Acceptance Checks

Every ticket workspace (`.ws/t-<N>`) is graded by a fresh-context, read-only, **VCS-blind** `reviewer` with no build history (both `implementer` and `reviewer` are blocked by `guards.py` / `hooks.py` from running mutating git commands):

- **`precheck.py --ws` fast-path**: when the orchestrator supplies a passing `precheck.py` receipt (`verify_ok: true`) and filtered diff for `.ws/t-<N>`, `reviewer` completes a **1–2 turn read-only spec and security audit** directly from the receipt, filtered diff, and targeted file reads inside `.ws/t-<N>` — skipping redundant worktree setup and verify re-runs. When no passing receipt is supplied, `reviewer` inspects `.ws/t-<N>` read-only or asks the orchestrator to run `precheck.py --ws`.
- **Spec & standards**: checks the diff against every acceptance criterion, repository conventions (`AGENTS.md`), security boundaries, and test quality.
- **Visual acceptance check (UI / layout / media tickets)**: whenever a diff changes visible UI, styling, or rendered media, `implementer` must apply `agency-frontend-design`, capture desktop + mobile screenshots via `/browser`, and attach the screenshot paths and visual-check notes; `reviewer` inspects the rendered screenshots directly and returns `FAIL` on visual defects or missing visual verification.
- **Protected-path rules**: edits to protected paths are an automatic `FAIL` enforced deterministically by `guards.py`, `precheck.py`, `ops.py ship`, and `CODEOWNERS`. `DIFF_PROTECTED_PATH` anchors `.agents/`, `.git/`, `.github/`, `.agency/`, `.mcp.json`, and `STATUS.md` at the repository root (so template source copies under `harness/` inside `groundhog-agency` are not falsely flagged), while keeping nested `AGENTS.md` protected everywhere. Dependency manifests and lockfiles remain blocked unless listed in `## Expected files`.
  - **Plugin repositories & MCP configs**: `.mcp.json` remains unconditionally protected because IDEs auto-load root `.mcp.json` on repository open. For plugin repositories shipping an MCP server configuration, use `mcp_config.json` referenced from `plugin.json` (e.g. `"mcpServers": "./mcp_config.json"`), or have the maintainer commit `.mcp.json` directly.

### Recommended Model Tiering

Map the three agency tiers consistently across workflows and subagents (`medium` is the default for interactive sessions, M-ticket `implementer`s, and `reviewer`s):

| Tier | Roles | Setting |
|---|---|---|
| **Tier 1 (`high`/`pro`)** | Reserved strictly for `/agency-spec`, `/agency-architect`, and retry `#2` escalations | `pro` (never interactive sessions, M-ticket `implementer`, or `reviewer`) |
| **Tier 2 (`medium` default)** | Orchestrator, M-ticket `implementer`, `reviewer`, `/agency-retro`, `researcher` | `medium` / `inherit` |
| **Tier 3 (`flash`)** | S-ticket `implementer`, `scout` (`file:line` lookups) | `flash` / `flash_lite` |

- **Mid-thread rule:** never switch models mid-thread past 50k context (use `/agency-handoff` or spawn a fresh subagent instead).
- **Read hygiene:** Batch independent read-only tool calls in one parallel turn; never re-read an unchanged file already in context.

### Streaming DAG Workflows & `agency-ops` Orchestration

- **Workflows (`next_batch.py`, `research_batch.py`, `architect_audit.py`) vs `/swarm`:** `run_workflow` scripts in `.agents/workflows/` fan out deterministic parallel work with structured JSON outputs:
  - `next_batch.py`: runs an `asyncio` streaming DAG worker pool (`concurrency` 4–6 for `/agency-next-all`, default `2` / max `3` for `/agency-next`) over **disjoint vertical-slice tickets** in separate git-free `.ws/t-<N>` CoW workspaces (`cp -c -R` on macOS APFS, `cp --reflink=auto -R` on Linux, or stdlib copy fallback, recording base metadata in `.ws-meta.json`) and serialises `agency-ops ship <N> --ws .ws/t-<N>` as each worker finishes review.
  - `research_batch.py`: runs budgeted parallel `/agency-research` tracks with schema-validated findings and citations.
  - `architect_audit.py`: audits top git-churn hotspots in parallel for `/agency-architect`.
  - Reserve `/swarm` for **tightly coupled single-PR work** where multiple agents must collaborate on one shared change.
- **Deterministic orchestration & CoW workspaces (`agency-ops`):** `agency-ops` wraps `harness/tools/ops.py` (falling back to `python3 -I .agents/ops.py` when absent). Core subcommands (`sync`, `sync --all`, `pick`, `claim`, `ws`, `ship`) replace multi-turn shell glue: `ws create|diff|status|clean` manages `.ws/t-<N>` CoW workspaces, and `ship --ws` commits changes directly via GitHub GraphQL `createCommitOnBranch` (`agent-gh`, server-signed without local signing keys for up to 50 non-binary files / 25 MiB) or falls back to a temporary `--shared --no-checkout` clone with HTTPS origin rewrite + `agent-git push` (`git-fallback`). `board`, `watch` (open PR/CI status without `git pull`), `digest`, and `handoff` pair with `/schedule` and `/automation`:

```bash
agency-ops sync
agency-ops sync --all
agency-ops pick --max 2
agency-ops claim 42
agency-ops ws create 42 --force
agency-ops ws status
agency-ops ship 42 --ws .ws/t-42 --verdict PASS --reason "all criteria met"
agency-ops board
agency-ops board --serve --port 8765
agency-ops watch
agency-ops watch --prs 42,43
agency-ops digest --days 7 --format markdown
agency-ops handoff
```

### Runtime Hooks, Auto-Handoff & Transcript Guards (`hooks.py`)

`.agents/hooks.json` routes tool and invocation events through `.agents/hooks.py` (stdlib-only, `python3 -I` safe, backed by `guards.py` and `env.py`) for safety, token hygiene, and invisible automatic context handoff:

- **`pretool-read` (`PreToolUse` on `read_file`)**: denies unbounded whole-file reads exceeding `READ_LINE_LIMIT = 250` lines and replies with a `repomap.py outline` symbol map so the agent re-reads only the required line range. Also enforces conversation-scoped, mtime-aware duplicate-read blocking (tracked in `.agency/reads-<conv>.json`) to stop redundant re-reads of unchanged files.
- **`pretool-command` (`PreToolUse` on `run_command`)**: applies `guards.py` safety checks (including `CRED_IN_CMD` secret/credential checks and VCS-blind subagent boundary enforcement) and transparently wraps noisy commands (`pytest`, `make verify`, `ruff`, `pyright`, `git diff`/`status`/`log`/`show`) with `trim.py` to cap output bloat without altering exit codes.
- **`posttool` (`PostToolUse` on `edit_file` / `write_file`)**: automatically runs `ruff check --fix` and `ruff format` on edited `.py` files so formatting and simple lint issues are fixed immediately.
- **`preinvocation` (`PreInvocation` turn circuit breaker & transcript guards)**: enforces turn limits (`AGY_TURN_WARN=25`, `AGY_TURN_STOP=40`) and uses **non-locking defaults** when a session approaches its context ceiling instead of surfacing user-facing termination errors:
  - **`agency-ops handoff`** (fallback `python3 -I .agents/ops.py handoff`): after `/agency-handoff` rewrites `STATUS.md`, spawns a fresh continuation session invisibly via `ConversationService/CreateConversation`, marks `ctx_handoff_completed: true` in `.agency/guards-<conv>.json`, and lets the current turn end silently. Supports `--dry-run`, `--title`, `--model` (or `AGENCY_HANDOFF_MODEL`), `--project`, `--status`, `--prompt`, and `--conversation-id`; exits `0` with `{"spawned": false}` when the host language server env vars are unavailable.
  - **`AGENCY_CTX_WARN_TOKENS=120000`** / **`AGENCY_CTX_HALT_TOKENS=180000`**: warn and handoff context thresholds.
  - **`AGENCY_CTX_HALT_MODE`** (default `"handoff"`): crossing `AGENCY_CTX_HALT_TOKENS` injects an agent-only `systemMessage` directing `/agency-handoff` + `agency-ops handoff` without terminating. Set `"terminate"` to restore the legacy hard halt.
  - **`AGENCY_CTX_HANDOFF_GRACE_TURNS`** (default `3`): silent allow turns granted while the agent updates `STATUS.md` and runs `agency-ops handoff` before re-injecting a non-locking reminder.
  - **`AGENCY_MODEL_SWITCH_MODE`** (default `"warn"`): advises `/agency-handoff` via `systemMessage` on mid-thread model switches past `AGENCY_MODEL_SWITCH_CTX_TOKENS=50000`, avoiding errors during plan-to-execution transitions. Set `"terminate"` for one-shot termination.
  - **`AGENCY_IDLE_RESET_MODE`** (default `"warn"`): advises `/agency-handoff` via `systemMessage` on cold resume past `AGENCY_IDLE_RESET_SECS=300` and `AGENCY_IDLE_CTX_TOKENS=80000`. Set `"terminate"` for one-shot termination.

---

## 3. Allowlist-Friendly CLI Wrappers

Coding agents match persistent "always allow" rules by command prefix (the binary name and subcommand). Shell wrappers, pipes, chains, inline environment assignments, or full paths disable prefix matching and force repeated manual approval prompts.

Prefer these bare, standalone commands whenever Groundhog or `--link-bin` is installed:

| Wrapper | Purpose |
|---|---|
| `agent-git` | Repo-scoped git operations with dedicated signing key |
| `agent-gh` | Repo-scoped GitHub CLI via 1-hour GitHub App tokens |
| `agency-kb` | Cross-project BM25 knowledge-base search and note creation (`kb.py`) |
| `agency-gtq` | Slim verdict logging and factory quality metrics (`gtq.py`) |
| `agency-ops` | Deterministic orchestration (`sync`, `pick`, `claim`, `ws`, `ship`, `board`, `watch`, `digest`, `handoff`) |
| `agency-board` | Multi-project Kanban CLI and background loopback daemon (`board_ui.py`) |
| `agency-install` | Repository harness onboarding (`install.py` wrapper) |
| `make verify` | Repository lint, type-check, and test verification target |

**Invoke each command standalone:**

- Put the bare binary first (no `/usr/local/bin/...` or `python3 /abs/path/...` where a wrapper exists).
- Avoid pipes (`|`), command chains (`&&`, `;`), command substitutions (`$(...)`), and inline `VAR=` prefixes (rely on Groundhog's default author config rather than prefixing `AGENT_NAME=...`).
- Use `--body-file <file>` for multi-line PR or issue bodies.

```bash
# Recommended (prefix-matchable, no unnecessary approval prompts)
agent-git commit -m "feat: add parser (#12)"
agent-git push -u origin agent/implementer/t-12-parser
agent-gh pr create --base main --head agent/implementer/t-12-parser --label agent-authored --title "Add parser" --body-file /tmp/pr-body.md
agency-kb search "bm25 tokeniser" --top 5
agency-gtq metrics
agency-ops watch
agency-ops digest --days 7 --format markdown
agency-board up
agency-install /path/to/repo --ship
make verify

# Avoid (breaks prefix matching and triggers re-prompts)
AGENT_NAME="Bot" agent-git commit -m "feat: ..." && agent-git push -u origin ...
/usr/local/bin/agent-gh issue list | head -20
```

---

## 4. Token-Efficiency CLI Reference

Three stdlib-only scripts from `harness/tools/` (installed to `.agents/`) cut discovery, review, and command-output tokens:

| Tool | Subcommands / Usage | What it does |
|---|---|---|
| `repomap.py` | `outline <file>`, `map [--budget 1500]`, `pack <N>` | Extracts `symbol:start-end` line ranges (AST for `.py`, regex for TS/JS/Go/Rust/MD), caches a token-budgeted repo symbol map in `.agency/repomap.txt`, and packs ticket `#N` + map + expected-file outlines into one compact prompt payload. |
| `precheck.py` | `--ticket <N> --ws .ws/t-<N>` (or `--branch <ref>`) `[--verify "make verify"]` | Zero-token deterministic pre-review gate: diffs `.ws/t-<N>` against its recorded `base_commit` via `workspace.py` (or checks out `--branch` in a temporary worktree), runs verify (preferring offline `agent-box --dir`), checks protected paths (`guards.diff_problems` / `_workspace_diff_problems`), `## Expected files` scope, and newly skipped/deleted tests, then prints a JSON receipt + filtered diff for `reviewer`'s 1–2 turn fast-path. |
| `trim.py` | `trim.py -- <cmd...>` | Transparent CLI output compressor: auto-detects `rtk` on `PATH` for supported tools (`pytest`, `git`, `gh`, `ruff`, `cargo`, `npm`) and falls back to stdlib compression (strips ANSI/spinners, collapses passing `pytest` output, trims `git status`/`git diff` boilerplate, caps output at 4,000 characters with head+tail preservation while keeping exit codes and failure lines intact). |

```bash
python3 -I .agents/repomap.py outline src/app.py
python3 -I .agents/repomap.py map --budget 1500
python3 -I .agents/repomap.py pack 42
python3 -I .agents/precheck.py --ticket 42 --ws .ws/t-42
python3 -I .agents/trim.py -- pytest -q
```

---

## 5. Cross-Project Knowledge Base ("Second Brain")

Learnings live as plain, git-friendly Markdown files with YAML frontmatter in `~/.agency-kb/` (override with `AGENCY_KB_DIR`), searchable offline via Okapi BM25 (`kb.py` — zero vector DB, zero API keys). Skills use bare `agency-kb` and fall back to `python3 .agents/kb.py`:

```bash
agency-kb search "ffmpeg sidechain ducking" --top 5

agency-kb add \
  --kind library \
  --title "vhs Catppuccin Mocha terminal recordings" \
  --tags "cli,video,vhs" \
  --project demo-builder \
  --body "Use Set Theme Catppuccin Mocha and Sleep 500ms after Enter for clean pacing."

agency-kb list --kind pitfall
```

Categories: `pattern`, `library`, `pitfall`, `retro`. You can `git init ~/.agency-kb` and sync it to a private repo if you want your second brain across machines.

---

## 6. Factory Quality Metrics (`gtq.py` / `agency-gtq`)

`gtq.py` is a slim verdict and metrics CLI (`verdict` and `metrics`) that logs reviewer verdicts to `.agency/verdicts.csv`, tracks hook character savings in `.agency/events.jsonl`, and emits verdict events to `~/.agency/board.db`:

```bash
agency-gtq verdict --ticket 12 --attempt 1 --result PASS --reason "all criteria met"
agency-gtq metrics
agency-gtq metrics --json
```

---

## 7. Multi-Project Kanban Board (`agency-board` & `agency-ops board`)

Across repositories, `board.py` and `board_ui.py` maintain a central local SQLite telemetry ledger in `~/.agency/board.db` (WAL mode) and repository registry in `~/.agency/repos.json` (override directory with `AGENCY_HOME`):

- **Automatic updates**: `install.py` and `install.py --migrate-workspaces` register repositories in `~/.agency/repos.json` and `board.db`; `ops.py` (`sync`, `claim`, `ship`, `watch`), `hooks.py`, and `gtq.py` record ticket lifecycle transitions (`ready`, `claimed`, `implementing`, `precheck_fail`, `precheck_pass`, `review_pass`, `review_fail`, `shipped`, `needs_human`, `merged`) along with harness label, model, attempt, turn count, and PR URL.
- **Standalone CLI & background daemon (`agency-board`) and orchestrator (`agency-ops board`)**:

```bash
agency-board                         # compact terminal summary (default: cli)
agency-board cli --repo owner/repo   # filter CLI board by repo (or --harness)
agency-board up --port 8765          # start loopback 127.0.0.1 web UI daemon
agency-board status                  # check background daemon status
agency-board restart                 # restart background daemon
agency-board down                    # stop background daemon
agency-board sync                    # run ops.py sync --all across registered repos

agency-ops sync --all
agency-ops board
agency-ops board --serve --port 8765
```

`agency-board` (`cli`) / `agency-ops board` prints a compact column summary (`Ready`, `In Progress`, `In Review / CI`, `Needs Human`, `Done`), while `agency-board up` / `agency-ops board --serve` launches a zero-dependency HTTP UI bound strictly to `127.0.0.1` (default port `8765`, daemonised by default or `--foreground`, polling `/api/board` every 5 seconds with repo and harness filters).

---

## 8. Plugin Scoping (Turn-1 Token Reduction)

Heavy or project-specific global plugins in `~/.gemini/config/plugins/` inject skill descriptions and MCP server catalogues on Turn 1 of every conversation regardless of whether the current repository uses them. `harness/runtime/plugins.py` (installed to `.agents/plugins.py`) + `install.py --plugins` lets you move heavy plugins into a stash directory (`~/.gemini/plugins-stash` by default) and opt in per workspace via `.agents/plugins.json`:

```bash
# 1. Audit global plugins (~/.gemini/config/plugins/ and config.json) and Turn-1 token estimates
python3 .agents/plugins.py audit

# 2. Preview stashing heavy/project-specific plugins (dry-run by default; prints .agents/plugins.json snippet)
python3 .agents/plugins.py stash cloudflare notion worldbuilder

# 3. Apply the moves (handles symlinks safely and backs up config.json before updating)
python3 .agents/plugins.py stash cloudflare notion worldbuilder --apply

# 4. Enable only the plugins a specific workspace needs in .agents/plugins.json
python3 ~/groundhog-agency/install.py /path/to/your/repo --plugins cloudflare,notion
```

To use a custom stash path, pass `--stash-dir <path>` to `plugins.py` and `--plugins-dir <path>` to `install.py` (default: `~/.gemini/plugins-stash`). Re-running `install.py --plugins ...` updates the matching entry in `.agents/plugins.json` without clobbering unrelated `entries` or `inherits`. *(Legacy note: earlier versions named this helper `agy_plugins.py` with `--agy-plugins` and `--agy-plugins-dir`.)*

---

## 9. Installer Flags Reference

- `--dry-run`: preview files, readiness checks, labels, ruleset, and PR without changing anything.
- `--check`: read-only drift check against the target repository; prints any missing, differing, or obsolete managed files and exits `1` if drift is found, `0` if clean.
- `--migrate-workspaces`: safely migrate an existing repository from legacy worktrees (`.worktrees/`, `.agency/wt/`, and host `~/.gemini/antigravity/worktrees/` directories) to `.ws/` CoW workspaces: removes stale worktrees, runs `git worktree prune`, deletes merged/squash-merged `agent/*`, `workflow-self-*`, and `subagent-*` branches (detecting `[gone]` / `: gone]` upstreams, `merge-base --is-ancestor`, and merged PR head SHAs via `agent-gh`/`gh` unless `--offline`) while preserving unmerged and non-agency branches, adds `.ws/` to `.git/info/exclude`, and registers the repository in `~/.agency/repos.json` and `~/.agency/board.db`. Supports `--dry-run` and `--offline`.
- `--offline`: file-only install (no GitHub API calls).
- `--force`: overwrite managed harness files that differ and prune obsolete `.agents/` files.
- `--plugins <names>`: comma-separated plugin names to generate or update in `.agents/plugins.json` (`entries` + `include_only`).
- `--plugins-dir <path>`: stash directory path recorded in `.agents/plugins.json` (default: `~/.gemini/plugins-stash`).
- `--owner @user`: explicit `CODEOWNERS` handle (auto-detected from `origin` when omitted).
- `--human-review`: force 1 required approval + `CODEOWNERS` review + `needs-human-review` label.
- `--required-check NAME` (repeatable): add a required CI status check to the default-branch ruleset (e.g. `--required-check verify` matching `.github/workflows/verify.yml`). On an `autonomous` repo using `agent-git`/`agent-gh`, it also enables `allow_auto_merge` so `/agency-next` and `/agency-next-all` can queue `agent-gh pr merge --squash --auto --delete-branch`; GitHub merges only after those checks pass. Personal `gh` logins never get auto-merge enabled.
- `--no-labels` / `--no-ruleset`: skip individual GitHub setup steps.
- `--link-skills`: install personal `agency-<name>` skill copies (marked with `.groundhog-agency`) into `~/.gemini/config/skills/` and `~/.agents/skills/`, so they never shadow a repo's own custom skills. Re-run to update after pulling this repo. Removes legacy links left in `~/.codex/skills/` and `~/.gemini/antigravity/skills/`.
- `--link-bin`: install executable `~/.local/bin/` wrappers (`agency-ops`, `agency-kb`, `agency-gtq`, `agency-board`, `agency-install`) pointing at `harness/tools/` and `install.py`.
- `--ship`: selectively stage and commit only installer-written/managed paths (never `git add -A`), push `agent/setup/groundhog-agency`, open a draft PR (standalone or `human-review`) or squash-merge (`autonomous` with `agent-git`/`agent-gh`), and switch back to the auto-detected default branch (`origin/HEAD`, falling back to `main`).

---

## 10. Security

Read **[SECURITY.md](SECURITY.md)** before enabling autonomous merges on any repository.
