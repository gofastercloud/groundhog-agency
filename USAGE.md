# groundhog-agency — Complete Usage Guide

`groundhog-agency` works **standalone on any macOS or Linux machine** (only Python 3.9+, `git`, and `gh` required) and optionally upgrades to **Groundhog**'s scoped GitHub App broker (`agent-git`/`agent-gh`) and offline `agent-box` containers when present.

For the full layered security architecture — OS sandbox, fail-closed `PreToolUse` hooks, GitHub App broker vs standalone `gh` residual risk, offline `agent-box`, Branch Rulesets, and prompt-injection boundaries — see **[SECURITY.md](SECURITY.md)**.

---

## 1. Installation

### Standalone (no Groundhog required)

```bash
git clone https://github.com/gofastercloud/groundhog-agency.git ~/groundhog-agency

# Optional: install personal agency-* skill copies for Claude Code, Antigravity, and Codex
python3 ~/groundhog-agency/install.py --link-skills

# Onboard a target repository (writes harness, checks readiness, creates labels & ruleset, ships PR)
python3 ~/groundhog-agency/install.py /path/to/your/repo --ship
```

- `--link-skills` installs prefixed `agency-<name>` **copies** (with `name: agency-<name>` in `SKILL.md` and a `.groundhog-agency` marker) into the 3 global skill directories each tool actually reads:
  - `~/.claude/skills` (Claude Code)
  - `~/.gemini/config/skills` (Antigravity)
  - `~/.agents/skills` (Codex)
  Using prefixed copies ensures personal skills never shadow a repository's own `/spec` etc. and a `git pull` does not silently alter active skills (re-run `--link-skills` to update). It refuses to replace an existing real directory, foreign symlink, or traverse a symlinked parent, and removes legacy symlinks left by earlier versions in `~/.codex/skills` and `~/.gemini/antigravity/skills`.
- `--ship` creates `agent/setup/groundhog-agency`, **selectively stages and commits only the files written or managed by the installer** (never `git add -A`, leaving unrelated dirty or untracked files untouched), and auto-detects the repository's default branch from `origin/HEAD` (falling back to `main`).
- In standalone mode (`git` + `gh` with your personal login), `--ship` automatically enforces `human-review` mode and opens a **draft PR** for human review and merge (see [SECURITY.md](SECURITY.md#3-groundhog-broker-vs-standalone-gh-mode)).
- When installing Claude Code support, `CLAUDE.md` automatically imports `@AGENTS.md` so Claude Code continues to read shared repository rules alongside compact instructions.

### With Groundhog (recommended hardened setup)

Enable `agent_git_enabled: true` and `agency_enabled: true` in Groundhog's `custom/config.yml`, then run:

```nu
./groundhog ansible --tags "dev-tools,agent-git,agency"
agency-install /path/to/your/repo --required-check verify --ship
```

With Groundhog installed, `agency-install` automatically uses `agent-git`/`agent-gh` (1-hour single-repo GitHub App tokens + dedicated signing-only SSH key), detects `autonomous` vs `human-review` repo policies, backs `~/.agency-kb` in `custom/agency-kb/` for cross-Mac sync, and `implementer`/`reviewer` default to offline `agent-box` containers. Passing `--required-check <CI check>` (e.g. `verify` from `.github/workflows/verify.yml`) on an `autonomous` broker repo turns on `allow_auto_merge` and writes narrow trailing-wildcard `AUTONOMOUS_ALLOW` rules into `.claude/settings.json`.

---

## 2. Core Workflow (All 9 Skills)

| Skill | What it does |
|---|---|
| `/spec <idea>` | Consults `~/.agency-kb` for past patterns and pitfalls, grills you (≤10 Qs), creates a `spec` issue + small vertical-slice tickets (`S`/`M`, acceptance criteria, expected files, blockers), and links all tickets from the spec issue via `agent-gh issue comment` (user-invoked only; Codex `allow_implicit_invocation: false`). |
| `/next [N]` | Syncs `main` (`agent-git pull --ff-only --prune`, updating `~/.agency/board.db`), inspects open `agent-authored` PRs for failed CI checks (labelling failed tickets `needs-human`), then claims up to `N` (default 2, max 3) unblocked, file-disjoint `ready-for-agent` tickets authored by the trusted maintainer → provisions git-free `.ws/t-<N>` CoW workspaces (`agency-ops ws create <N>`) → packs ticket context via `repomap.py pack` → spawns VCS-blind `implementer`s inside `.ws/t-<N>` → runs deterministic `precheck.py --ws` gate → fresh-context VCS-blind `reviewer` grades each diff → logs verdict → ships via `agency-ops ship <N> --ws .ws/t-<N>` (server-signed GitHub GraphQL `createCommitOnBranch` via `agent-gh`, or HTTPS git-clone fallback) and cleans `.ws/t-<N>` (queueing `agent-gh pr merge --squash --auto --delete-branch` on autonomous repos). |
| `/next-all [max]` | Runs `/next` continuously batch-by-batch (default cap 10) until the backlog is drained, a blocker or human-review cap (3 draft PRs) is hit, or context/usage limits trigger. |
| `/full-auto <idea>` | Opt-in one-shot mode (user-invoked only; Codex `allow_implicit_invocation: false`): consults KB + scouts repo, writes spec + `ready-for-agent` tickets without pausing, links tickets via `agent-gh issue comment`, drains them with `/next-all`, and finishes with `/retro`. |
| `/architect [path]` | Surveys git-churn hotspots (via `.agents/workflows/architect_audit.py` on Antigravity) to find shallow modules, leaky abstractions, and deepening refactor candidates (never edits code directly; user-invoked only; Codex `allow_implicit_invocation: false`). |
| `/frontend-design <brief>` | Vendor-agnostic anti-slop UI, typography, layout, and mandatory desktop + mobile screenshot self-verification rules (derived from Google DeepMind `demolab` guidance; **mandatory and auto-applied** on every UI, styling, or rendered-media ticket). |
| `/research <question>` | Budgeted (8–12 steps/track) parallel primary-source research (via `.agents/workflows/research_batch.py` on Antigravity) using `researcher` (`WebSearch`/`WebFetch`, read-only, no `Bash`) and `scout`, with straggler cancellation before `/spec`. |
| `/retro [scope]` | Reviews recent PRs and `.agency/verdicts.csv`, distils reusable patterns, library notes, and pitfalls into `~/.agency-kb/`, and suggests `AGENTS.md` updates. |
| `/handoff` | Rewrites `STATUS.md` (≤40 lines), records daily spend, and on Antigravity invisibly spawns a continuation session via `agency-ops handoff` (or prompts `/clear` elsewhere). |

### Reviewer & Visual Acceptance Checks

Every ticket workspace (`.ws/t-<N>`) is graded by a fresh-context, read-only, **VCS-blind** `reviewer` with no build history (both `implementer` and `reviewer` are blocked by `gtq.py` / `agy_hooks.py` from running mutating git commands):

- **`precheck.py --ws` fast-path**: when the orchestrator supplies a passing `precheck.py` receipt (`verify_ok: true`) and filtered diff for `.ws/t-<N>`, `reviewer` completes a **1–2 turn read-only spec and security audit** directly from the receipt, filtered diff, and targeted file reads inside `.ws/t-<N>` — skipping redundant worktree setup and verify re-runs. When no passing receipt is supplied, `reviewer` inspects `.ws/t-<N>` read-only or fails asking the orchestrator to run `precheck.py --ws` (manual `.worktrees/review-t-<N>` verification remains available as a `--branch` fallback).
- **Spec & standards**: checks the diff against every acceptance criterion, repository conventions (`AGENTS.md` / `CLAUDE.md`), security boundaries, and test quality.
- **Visual acceptance check (UI / layout / media tickets)**: whenever a diff changes visible UI, styling, or rendered media, `implementer` must apply `/frontend-design` and attach desktop + mobile screenshot paths/notes, and `reviewer` inspects the rendered screenshots or clips directly (layout, contrast, alignment, overflow, font/scale caps, anti-slop clutter, hero composition) and returns `FAIL` on violations or missing visual verification.
- **Protected-path rules**: edits to protected paths are an automatic `FAIL` enforced deterministically by `guards.py`, `precheck.py`, `ops.py ship`, and `CODEOWNERS`. `DIFF_PROTECTED_PATH` anchors `.claude/`, `.agents/`, `.git/`, `.github/`, `.agency/`, `.mcp.json`, and `STATUS.md` at the repository root (so source fixtures or harness copies inside subdirectories are not falsely flagged), while keeping nested `AGENTS.md`, `CLAUDE.md`, and `CLAUDE.local.md` protected everywhere. Dependency manifests and lockfiles remain blocked unless listed in `## Expected files`.
  - **Plugin repositories & MCP configs**: `.mcp.json` remains unconditionally protected because IDEs auto-load root `.mcp.json` on repository open. For plugin repositories shipping an MCP server configuration, use `mcp_config.json` referenced from `plugin.json` or `.claude-plugin/plugin.json` (e.g. `"mcpServers": "./mcp_config.json"`), or have the maintainer commit `.mcp.json` directly.

### Recommended Vendor-Agnostic Model Tiering

Map the three agency tiers onto whichever AI vendor you are running (`medium` is the default for interactive `agy` sessions, M-ticket `implementer`s, and `reviewer`s):

| Tier | Roles | Claude Code | Antigravity | Codex |
|---|---|---|---|---|
| **Tier 1 (`high`/`pro`)** | Reserved strictly for `/spec`, `/architect`, and retry #2 escalations | Sonnet + Opus `advisorModel` (`high`) | `pro` / `high` (never interactive `agy`, M-ticket `implementer`, or `reviewer`) | Top reasoning model (`high`) |
| **Tier 2 (`medium` default)** | Interactive `agy` / Orchestrator, M-ticket `implementer`, `reviewer`, `/retro`, `researcher` | Sonnet (`medium`; `researcher`: `low`) | `medium` default (`inherit` on `medium`-default sessions, never `pro`/`high`) | Standard coding model (`medium`) |
| **Tier 3 (`flash`/`low`)** | S-ticket `implementer`, `scout` (`file:line` lookups) | Haiku (`low`) | `flash` (`flash_lite` / `flash`) | Fast lightweight model (`low`) |

- **Mid-thread rule:** never switch models mid-thread past 50k context (use `/handoff` or spawn a fresh subagent instead).
- **Read hygiene:** Batch independent read-only tool calls in one parallel turn; never re-read an unchanged file already in context.

### Cross-Vendor Runtime Ergonomics

The workflow remains vendor-agnostic while routing each runtime to its native interaction, verification, and scheduling primitives:

| Capability | Antigravity | Claude Code | Codex |
|---|---|---|---|
| **Spec questioning (`/spec`)** | `ask_question` / `/grill-me` multiple-choice | `AskUserQuestion` multiple-choice | Plain one-at-a-time text fallback |
| **Visual verification (`/frontend-design`)** | `/browser` subagent | Playwright / Chrome DevTools MCP | Headless Playwright CLI (`npx playwright screenshot`) |
| **Outer-loop continuity (`/full-auto`)** | Pair with `/goal` across outer phases | Sequential phases + `/next-all` | Sequential phases + `/next-all` |
| **PR watch & digest scheduling** | `/schedule` & `/automation` | `/loop` | Codex cron |

- **Workflows (`next_batch.py`, `research_batch.py`, `architect_audit.py`) vs `/swarm`:** on Antigravity, `run_workflow` scripts in `.agents/workflows/` fan out deterministic parallel work with structured JSON outputs:
  - `next_batch.py` (or `/next` + `agency-ops` on Claude Code and Codex): parallelises **disjoint vertical-slice tickets** into separate git-free `.ws/t-<N>` CoW workspaces (`cp -c -R` on macOS APFS, `cp --reflink=auto -R` on Linux, or stdlib copy fallback, recording base metadata in `.ws-meta.json`) and ships separate PRs via `agency-ops ship <N> --ws .ws/t-<N>`.
  - `research_batch.py`: runs budgeted parallel `/research` tracks with schema-validated findings and citations.
  - `architect_audit.py`: audits top git-churn hotspots in parallel for `/architect`.
  - Reserve `/swarm` for **tightly coupled single-PR work** where multiple agents must collaborate on one shared change.
- **Deterministic orchestration, CoW workspaces & Kanban board (`agency-ops`):** `agency-ops` is the bare wrapper for `ops.py` (falling back to `python3 -I .agents/ops.py` or `python3 -I .claude/hooks/ops.py` when absent). Core batch subcommands (`sync`, `sync --all`, `pick`, `claim`, `ws`, `ship`) replace multi-turn shell glue in `/next`: `ws create|diff|status|clean` manages `.ws/t-<N>` CoW workspaces, and `ship --ws` commits changes directly via GitHub GraphQL `createCommitOnBranch` (`agent-gh`, server-signed without local signing keys for up to 50 non-binary files / 25 MiB) or falls back to a temporary `--shared --no-checkout` clone with HTTPS origin rewrite + `agent-git push` (`git-fallback`). `board` (`--cli` / `--serve`), `watch` (open PR/CI status without `git pull`), and `digest` (summarise verdict metrics, open issues, and open PRs in JSON or `--format markdown`) pair with Antigravity `/schedule` & `/automation`, Claude Code `/loop`, or Codex cron:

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
```

### Antigravity Hooks, Auto-Handoff & Transcript Guards (`agy_hooks.py`)

Antigravity's `.agents/hooks.json` routes four hook events through `agy_hooks.py` (stdlib-only, `python3 -I` safe) for safety, token hygiene, and invisible auto-handoff:

- **`pretool-read` (`PreToolUse` on `read_file`)**: denies unbounded whole-file reads exceeding `READ_LINE_LIMIT = 250` lines and replies with a `repomap.py outline` symbol map so the agent re-reads only the required line range. Also enforces conversation-scoped, mtime-aware duplicate-read blocking (tracked in `.agency/agy-reads-<conv>.json`) to stop redundant re-reads of unchanged files.
- **`pretool-command` (`PreToolUse` on `run_command`)**: applies `gtq.py` safety guards (including `CRED_IN_CMD` secret/credential checks and subagent boundary enforcement) and transparently wraps noisy commands (`pytest`, `make verify`, `git diff`, `git status`) with `trim.py` to cap output bloat without altering exit codes.
- **`posttool` (`PostToolUse` on `edit_file` / `write_file`)**: automatically runs `ruff check --fix` and `ruff format` on edited `.py` files so formatting and simple lint issues are fixed immediately.
- **`preinvocation` (`PreInvocation` turn circuit breaker & transcript guards)**: enforces turn limits (`AGY_TURN_WARN=25`, `AGY_TURN_STOP=40`) and uses **non-locking defaults** when a session approaches its context ceiling instead of surfacing user-facing termination errors:
  - **`agency-ops handoff`** (fallback `python3 -I .agents/ops.py handoff`): after `/handoff` rewrites `STATUS.md`, spawns a fresh Antigravity continuation session invisibly via `ConversationService/CreateConversation`, marks `ctx_handoff_completed: true` in `.agency/agy-guards-<conv>.json`, and lets the current turn end silently. Supports `--dry-run`, `--title`, `--model` (or `AGENCY_HANDOFF_MODEL`), `--project`, `--status`, `--prompt`, and `--conversation-id`; exits `0` with `{"spawned": false, "runtime": "non-antigravity"}` outside Antigravity.
  - **`AGENCY_CTX_WARN_TOKENS=120000`** / **`AGENCY_CTX_HALT_TOKENS=180000`**: warn and handoff context thresholds.
  - **`AGENCY_CTX_HALT_MODE`** (default `"handoff"`): crossing `AGENCY_CTX_HALT_TOKENS` injects an agent-only `systemMessage` directing `/handoff` + `agency-ops handoff` without terminating. Set `"terminate"` to restore the legacy hard halt.
  - **`AGENCY_CTX_HANDOFF_GRACE_TURNS`** (default `3`): silent allow turns granted while the agent updates `STATUS.md` and runs `agency-ops handoff` before re-injecting a non-locking reminder.
  - **`AGENCY_MODEL_SWITCH_MODE`** (default `"warn"`): advises `/handoff` via `systemMessage` on mid-thread model switches past `AGENCY_MODEL_SWITCH_CTX_TOKENS=50000`, avoiding errors during Antigravity plan-to-execution transitions. Set `"terminate"` for one-shot termination.
  - **`AGENCY_IDLE_RESET_MODE`** (default `"warn"`): advises `/handoff` via `systemMessage` on cold resume past `AGENCY_IDLE_RESET_SECS=300` and `AGENCY_IDLE_CTX_TOKENS=80000`. Set `"terminate"` for one-shot termination.

---

## 3. Allowlist-Friendly CLI Wrappers

Coding agents match persistent "always allow" rules by command prefix (the binary name and subcommand). Shell wrappers, pipes, chains, inline environment assignments, or full paths disable prefix matching and force repeated manual approval prompts.

Prefer these bare, standalone commands whenever Groundhog or the harness is installed:

| Wrapper | Purpose |
|---|---|
| `agent-git` | Repo-scoped git operations with dedicated signing key |
| `agent-gh` | Repo-scoped GitHub CLI via 1-hour GitHub App tokens |
| `agency-kb` | Cross-project BM25 knowledge-base search and note creation |
| `agency-gtq` | Verdict logging, factory quality metrics, and spend reports |
| `agency-ops` | Deterministic orchestration (`sync`, `pick`, `claim`, `ws`, `ship`, `board`, `watch`, `digest`, `handoff`) |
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
agency-install /path/to/repo --ship
make verify

# Avoid (breaks prefix matching and triggers re-prompts)
AGENT_NAME="Bot" agent-git commit -m "feat: ..." && agent-git push -u origin ...
/usr/local/bin/agent-gh issue list | head -20
```

---

## 4. Token-Efficiency CLI Reference

Three stdlib-only scripts (installed to `.agents/` and `.claude/hooks/`) cut discovery, review, and command-output tokens across all three vendors:

| Tool | Subcommands / Usage | What it does |
|---|---|---|
| `repomap.py` | `outline <file>`, `map [--budget 1500]`, `pack <N>` | Extracts `symbol:start-end` line ranges (AST for `.py`, regex for TS/JS/Go/Rust/MD), caches a token-budgeted repo symbol map in `.agency/repomap.txt`, and packs ticket `#N` + map + expected-file outlines into one compact prompt payload. |
| `precheck.py` | `--ticket <N> --ws .ws/t-<N>` (or `--branch <ref>`) `[--verify "make verify"]` | Zero-token deterministic pre-review gate: diffs `.ws/t-<N>` against its recorded `base_commit` via `workspace.py` (or checks out `--branch` in a temporary worktree), runs verify (preferring offline `agent-box --dir`), checks protected paths (`gtq.diff_problems` / `_workspace_diff_problems`), `## Expected files` scope, and newly skipped/deleted tests, then prints a JSON receipt + filtered diff for `reviewer`'s 1–2 turn fast-path. |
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

Learnings live as plain, git-friendly Markdown files with YAML frontmatter in `~/.agency-kb/` (override with `AGENCY_KB_DIR`), searchable offline via Okapi BM25 (`kb.py` — zero vector DB, zero API keys). Shared skills use bare `agency-kb` and fall back to `.agents/kb.py` (so Codex-only and Antigravity-only installs work without `.claude/hooks/`):

```bash
# With Groundhog's bare wrapper (or `python3 .agents/kb.py` standalone)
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

## 6. Factory Quality Metrics & Spend Reports

Every reviewer verdict is logged to `.agency/verdicts.csv`, and Claude Code session spend is logged to `.agency/ledger.csv`. Shared skills use bare `agency-gtq` and fall back to `.agents/gtq.py` (no `.claude/hooks/` dependency for Codex or Antigravity):

```bash
# With Groundhog's bare wrapper (or `python3 .agents/gtq.py` standalone)
agency-gtq verdict --ticket 12 --attempt 1 --result PASS --reason "all criteria met"
agency-gtq metrics
agency-gtq report --days 7 --by agent_type
agency-gtq report --ledger .agency/ledger.csv --by ticket
```

---

## 7. Live Terminal Dashboard

```bash
python3 .claude/hooks/dash.py up --vendor claude             # tmux: Claude Code left, dashboard right
python3 .claude/hooks/dash.py up --vendor claude --code-mode # experimental Code Mode (Claude Code 2.1.323+)
python3 .agents/dash.py up --vendor codex                    # tmux: Codex left, dashboard right (vendor-agnostic, no .claude/ required)
python3 .agents/dash.py --once                               # one snapshot (or python3 .claude/hooks/dash.py --once)
```

(When Groundhog is installed, `agency-dash` is also available as a bare wrapper. On Codex/Antigravity-only installs without `.claude/`, use `.agents/dash.py` directly.)

### Multi-Project Kanban Board (`agency-ops board` & `~/.agency/board.db`)

Across repositories, `board.py` and `board_ui.py` maintain a central local SQLite telemetry ledger in `~/.agency/board.db` (WAL mode) and repository registry in `~/.agency/repos.json` (override directory with `AGENCY_HOME`):

- **Automatic updates**: `install.py` and `install.py --migrate-workspaces` register repositories in `~/.agency/repos.json` and `board.db`; `ops.py` (`sync`, `claim`, `ship`, `watch`), `agy_hooks.py`, and `gtq.py` record ticket lifecycle transitions (`ready`, `claimed`, `implementing`, `precheck_fail`, `precheck_pass`, `review_pass`, `review_fail`, `shipped`, `needs_human`, `merged`) along with harness (`claude`, `agy`, `codex`), model, attempt, turn count, and PR URL.
- **Multi-repo sync & board views**:

```bash
agency-ops sync --all
agency-ops board
agency-ops board --cli --repo owner/repo --harness claude
agency-ops board --serve --port 8765
```

`agency-ops board` (`--cli`, the default) prints a compact column summary (`Ready`, `In Progress`, `In Review / CI`, `Needs Human`, `Done`), while `--serve` launches a zero-dependency HTTP UI bound strictly to `127.0.0.1` (default port `8765`, polling `/api/board` every 5 seconds with repo and harness filters).

---

## 8. Antigravity Plugin Scoping (Turn-1 Token Reduction)

Antigravity loads every enabled global plugin in `~/.gemini/config/plugins/` on Turn 1 of every conversation, injecting its skill descriptions and MCP server catalogues regardless of whether the current repository uses them. Workspace `.agents/plugins.json` `exclude` rules cannot filter globally installed plugins, so `agy_plugins.py` + `install.py --agy-plugins` lets you move heavy or project-specific plugins into a stash directory (`~/.gemini/plugins-stash` by default) and opt in per workspace:

```bash
# 1. Audit global plugins (~/.gemini/config/plugins/ and config.json) and Turn-1 token estimates
python3 .agents/agy_plugins.py audit

# 2. Preview stashing heavy/project-specific plugins (dry-run by default; prints .agents/plugins.json snippet)
python3 .agents/agy_plugins.py stash cloudflare notion worldbuilder

# 3. Apply the moves (handles symlinks safely and backs up config.json before updating)
python3 .agents/agy_plugins.py stash cloudflare notion worldbuilder --apply

# 4. Enable only the plugins a specific workspace needs in .agents/plugins.json
python3 ~/groundhog-agency/install.py /path/to/your/repo --agy-plugins cloudflare,notion
```

To use a custom stash path, pass `--stash-dir <path>` to `agy_plugins.py` and `--agy-plugins-dir <path>` to `install.py` (default: `~/.gemini/plugins-stash`). Re-running `install.py --agy-plugins ...` updates the matching entry in `.agents/plugins.json` without clobbering unrelated `entries` or `inherits`.

---

## 9. Installer Flags Reference

- `--dry-run`: preview files, readiness checks, labels, ruleset, and PR without changing anything.
- `--check`: read-only drift check against the target repository for the selected `--vendors`; prints any missing or differing managed files and exits `1` if drift is found, `0` if clean.
- `--migrate-workspaces`: safely migrate an existing repository from legacy worktrees (`.worktrees/`, `.agency/wt/`, and repo-owned Antigravity `~/.gemini/antigravity/worktrees/` directories) to `.ws/` CoW workspaces: removes stale worktrees, runs `git worktree prune`, deletes merged/squash-merged `agent/*` and `workflow-self-*` branches (detecting `[gone]` / `: gone]` upstreams, `merge-base --is-ancestor`, and merged PR head SHAs via `agent-gh`/`gh` unless `--offline`) while preserving unmerged and non-agency branches, adds `.ws/` to `.git/info/exclude`, and registers the repository in `~/.agency/repos.json` and `~/.agency/board.db`. Supports `--dry-run` and `--offline`.
- `--offline`: file-only install (no GitHub API calls).
- `--force`: overwrite harness files that differ (never touches an existing `.claude/settings.json`; writes `.claude/settings.groundhog-agency.json` beside it and exits `2` so `--ship` halts until merged).
- `--vendors all|claude,antigravity,codex`: install only selected vendor adapters (Codex/Antigravity installs include `.agents/{dash,kb,gtq,board,board_ui,ops,workspace,precheck,repomap,trim,agy_hooks,agy_plugins}.py`, `.agents/hooks.json`, and `.agents/workflows/*.py` — `next_batch.py`, `research_batch.py`, `architect_audit.py` — with no `.claude/` directory).
- `--agy-plugins <names>`: comma-separated plugin names to generate or update in `.agents/plugins.json` (`entries` + `include_only`).
- `--agy-plugins-dir <path>`: stash directory path recorded in `.agents/plugins.json` (default: `~/.gemini/plugins-stash`).
- `--owner @user`: explicit `CODEOWNERS` handle (auto-detected from `origin` when omitted).
- `--human-review`: force 1 required approval + `CODEOWNERS` review + `needs-human-review` label.
- `--required-check NAME` (repeatable): add a required CI status check to the default-branch ruleset (e.g. `--required-check verify` matching `.github/workflows/verify.yml`). On an `autonomous` repo using `agent-git`/`agent-gh`, it also turns on `allow_auto_merge` and writes narrow trailing-wildcard `AUTONOMOUS_ALLOW` + `AUTONOMOUS_DENY` rules into `.claude/settings.json` (covering `agent-gh`, `agent-git`, and `agency-ops` `sync`/`pick`/`claim`/`ship`/`handoff` subcommands) so `/next` can orchestrate batches and queue `agent-gh pr merge --squash --auto --delete-branch` without prompting; GitHub merges only after those checks pass. Without it, autonomous merges ask each time. Personal `gh` logins never get these rules.
- `--no-labels` / `--no-ruleset`: skip individual GitHub setup steps.
- `--link-skills`: install personal `agency-<name>` skill copies (marked with `.groundhog-agency`) into `~/.claude/skills/` (Claude Code), `~/.gemini/config/skills/` (Antigravity), and `~/.agents/skills/` (Codex), so they never shadow a repo's own `/spec` etc. Re-run to update after pulling this repo. Removes legacy links left in `~/.codex/skills/` and `~/.gemini/antigravity/skills/`.
- `--ship`: selectively stage and commit only installer-written/managed paths (never `git add -A`), push `agent/setup/groundhog-agency`, open a draft PR (standalone or `human-review`) or squash-merge (`autonomous` with `agent-git`/`agent-gh`), and switch back to the auto-detected default branch (`origin/HEAD`, falling back to `main`).

---

## 10. Security & Legacy Compatibility

- Read **[SECURITY.md](SECURITY.md)** before enabling autonomous merges on any repository.
- Existing repositories that still carry a legacy `.claude/groupthinq.md` orchestrator file or `<!-- groupthinQ:start -->` marker remain recognised by `gtq.py` and `install.py` for smooth upgrades; new installations use `.claude/groundhog-agency.md` and `<!-- groundhog-agency:start -->`.
