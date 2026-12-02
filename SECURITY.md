# Security Model

`groundhog-agency` uses a **layered, defence-in-depth security model**. Local sandboxes, hooks, and deterministic pre-ship gates minimise blast radius and catch accidents or naive prompt injections early, while **server-side GitHub Branch Rulesets and `CODEOWNERS` are the authoritative enforcement boundary**.

---

## Platform Security Matrix

Enforcement depth varies by agent runtime, while deterministic pre-ship gates and server-side GitHub controls apply uniformly across all three platforms:

| Control Layer | Claude Code | Antigravity | Codex |
|---|---|---|---|
| **OS sandbox** | Mandatory macOS Seatbelt (`sandbox.enabled: true`, `failIfUnavailable: true`, `allowUnsandboxedCommands: false`) with `denyRead`, `denyWrite`, and `allowedDomains` network allowlist in `.claude/settings.json`; `implementer` runs in `.ws/t-<N>` CoW workspaces without `isolation: worktree` | None enforced by harness (host tool permissions; build/test commands run inside offline `agent-box` when installed over `.ws/t-<N>`) | Codex `workspace-write` sandbox restricting writes to the active repository / `.ws/t-<N>` CoW workspace (or `.worktrees/t-<N>` fallback) |
| **`PreToolUse` command guard** | `gtq.py pretool` (`matcher: "*"`, `python3 -I`, `|| exit 2`, `onFailure: "block"`, fail-closed): `CRED_IN_CMD`, `REPL` guard, `subagent_tool_denial` (including VCS-blind `GIT_SUBAGENT_MUTATIONS`), `main_tool_denial` (`origin`-pinned pushes, `DIFF_PROTECTED_PATH`, `agent_gh_denial`) | `.agents/hooks.json` → `agy_hooks.py pretool-command` (`run_command`, 10s, `python3 -I`, fail-closed): `gtq.CRED_IN_CMD`, `gtq.subagent_tool_denial` (VCS-blind `GIT_SUBAGENT_MUTATIONS`), `gtq.main_tool_denial`, `trim.py` wrapping | **Reduced local-hook posture**: no local `PreToolUse` command hook; relies on `workspace-write`, `precheck.py`, `ops.py ship`, `agent-git`/`agent-gh`, and server-side rulesets |
| **`PreToolUse` read guard** | `gtq.py pretool` (`Read`) + Seatbelt `denyRead`: blocks credentials (`CRED_PATH`, `~/.config/gh/**`, `.env*`, keys) with path/symlink normalisation | `agy_hooks.py pretool-read` (`read_file`, 10s, `python3 -I`, fail-closed): `gtq.CRED_PATH` check with `normpath` + `realpath`, `READ_LINE_LIMIT = 250` (`repomap.py outline`), duplicate-read block | **Reduced local-hook posture**: no local `PreToolUse` read hook |
| **`PreToolUse` write guard** | `gtq.py pretool` (`Edit`, `Write`, `MultiEdit`, `NotebookEdit`) + Seatbelt `denyWrite`: blocks credentials for all sessions and `PROTECTED_PATH` for subagents | `agy_hooks.py pretool-write` (`edit_file\|write_file`, 10s, `python3 -I`, fail-closed): blocks `gtq.CRED_PATH` for all sessions and `gtq.PROTECTED_PATH` for subagents with `normpath` + `realpath` | **Reduced local-hook posture**: no local `PreToolUse` write hook; protected paths are enforced post-hoc by `precheck.py`, `ops.py ship`, and server-side `CODEOWNERS` / rulesets |
| **Turn & usage limits** | Per-agent `maxTurns` (`implementer: 20`, `reviewer: 8`, `scout: 15`, `researcher: 20`) + `gtq.py` 90% subscription usage stop (`GTQ_USAGE_STOP_PERCENT`, `.agency/usage.json`) | `agy_hooks.py preinvocation` (`PreInvocation`, 10s): per-ticket turn circuit breaker (`AGY_TURN_WARN=25`, `AGY_TURN_STOP=40`) and transcript context guards (`120k` warn, `180k` handoff/terminate) | Bounded by Codex session/task limits and `.agents/roles/*.md` guidance (no local `PreInvocation` hook or `.agency/usage.json` stop) |
| **Role tool enforcement** | Explicit `.claude/agents/*.md` `tools:` frontmatter (`scout` & `researcher` omit `Bash`/`Edit`/`Write`) + `gtq.subagent_tool_denial` | Native subagent types (`research` read-only without shell/network, `browser` UI-only, `self` scoped by `.agents/roles/*.md` + `agy_hooks.py` subagent detection) | Sandbox mode per subagent + `.agents/roles/*.md` contracts + `agents/openai.yaml` (`allow_implicit_invocation: false`) on `spec`, `full-auto`, and `architect` |
| **Shared pre-ship & server-side gates** | `precheck.py`, `ops.py ship`, `agent-git`/`agent-gh` broker, offline `agent-box`, GitHub Branch Rulesets & `CODEOWNERS` | `precheck.py`, `ops.py ship`, `agent-git`/`agent-gh` broker, offline `agent-box`, GitHub Branch Rulesets & `CODEOWNERS` | `precheck.py`, `ops.py ship`, `agent-git`/`agent-gh` broker, offline `agent-box`, GitHub Branch Rulesets & `CODEOWNERS` |

> [!NOTE]
> **Codex reduced local-hook posture**: Codex does not execute `.claude/settings.json` (`gtq.py pretool`) or Antigravity `.agents/hooks.json` (`agy_hooks.py`) tool hooks. Local containment on Codex therefore rests on the `workspace-write` sandbox and git-free `.ws/t-<N>` CoW workspaces (or `.worktrees/t-<N>` fallback), while protected-path diffs, test-regression scans, scoped credentials, and merge policy are enforced deterministically by `precheck.py`, `ops.py ship`, `agent-git`/`agent-gh`, `agent-box`, and authoritative GitHub Branch Rulesets & `CODEOWNERS`.

---

## 1. Claude Code OS Seatbelt Sandbox

The Claude Code adapter (`.claude/settings.json`) enables mandatory OS-level sandboxing (`sandbox.enabled: true`, `sandbox.failIfUnavailable: true`, `sandbox.allowUnsandboxedCommands: false`) so commands cannot silently fall back to unsandboxed execution.

| Control | Scope & Enforced Rules |
|---|---|
| **Filesystem `denyRead`** | Blocks `~/.config/groundhog`, `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.kube`, `~/.config/gcloud`, `~/.azure`, `~/.docker`, `~/.netrc`, `~/.git-credentials`, `~/.npmrc`, `~/.pypirc`, `./**/.env`, `./**/.env.*`, `./**/*.pem`, `./**/*.key` |
| **Filesystem `denyWrite`** | Blocks `.agency`, `.git/hooks`, `.git/config`, `.mcp.json`, `AGENTS.md`, `CLAUDE.md`, `CLAUDE.local.md`, `**/.agents`, `**/.claude/{settings.json,settings.local.json,hooks,agents,skills,commands,rules,groundhog-agency.md,groupthinq.md}`, `**/.github/{workflows,CODEOWNERS}` |
| **Network allowlist** | `sandbox.network.allowedDomains` restricts outbound egress to `github.com`, `api.github.com`, `pypi.org`, `files.pythonhosted.org`, and `registry.npmjs.org` |
| **Base `deny` rules** | Blocks `Agent(general-purpose)`, `Agent(fork)`, `Read(~/.config/gh/**)`, `Bash(git credential*)`, `Bash(printenv*)`, `Bash(gh pr merge*)`, polling loops (`watch *`, `sleep *`, `gh pr checks --watch*`, `gh run watch*`), destructive/admin `gh`/`agent-gh` subcommands (`api`, `gist`, `auth`, `secret`, `variable`, `release`, `repo delete`), and direct/forced pushes to `main`, `master`, `HEAD`, or `refs/heads/main` |

### `AUTONOMOUS_ALLOW` & `AUTONOMOUS_DENY` (`install.py`)

When `install.py` configures an `autonomous` Groundhog broker repository with `--required-check NAME` (and a ruleset enabled), it writes narrow trailing-wildcard `AUTONOMOUS_ALLOW` rules (no wildcard before the subcommand) alongside `AUTONOMOUS_DENY`. Standalone personal `gh` repositories **never** receive `AUTONOMOUS_ALLOW`.

| Rule Set | Exact Entries |
|---|---|
| **`AUTONOMOUS_ALLOW`** (`agent-gh`) | `Bash(agent-gh issue list *)`, `Bash(agent-gh issue view *)`, `Bash(agent-gh issue comment *)`, `Bash(agent-gh issue edit --add-label *)`, `Bash(agent-gh issue edit --remove-label *)`, `Bash(agent-gh pr list *)`, `Bash(agent-gh pr view *)`, `Bash(agent-gh pr create *)`, `Bash(agent-gh pr merge --squash --auto --delete-branch *)` |
| **`AUTONOMOUS_ALLOW`** (`agent-git`) | `Bash(agent-git push -u origin agent/*)`, `Bash(agent-git pull --ff-only --prune)` |
| **`AUTONOMOUS_ALLOW`** (`agency-ops`) | `Bash(agency-ops sync)`, `Bash(agency-ops sync *)`, `Bash(agency-ops pick)`, `Bash(agency-ops pick *)`, `Bash(agency-ops claim *)`, `Bash(agency-ops ship *)`, `Bash(agency-ops handoff)`, `Bash(agency-ops handoff *)` |
| **`AUTONOMOUS_DENY`** | `Bash(agent-gh pr checks --watch*)`, `Bash(agent-gh run watch*)` |

---

## 2. Fail-Closed Hooks & Pre-Ship Gates

### 2a. `gtq.py` `PreToolUse` Fail-Closed Hook (Claude Code)

Every Claude Code tool call (`matcher: "*"`) passes through `.claude/hooks/gtq.py pretool`:

- **Isolated, fail-closed execution**: invoked with `python3 -I` (isolated mode — ignores `PYTHONPATH`, user site-packages, and current-directory imports), chained with `|| exit 2`, and configured with `"onFailure": "block"`. An internal `_pretool_failsafe` handler catches unhandled exceptions and returns an explicit `deny` decision so a hook error or timeout never fails open.
- **Path normalisation**: file arguments (`file_path`, `notebook_path`, `path`) are expanded (`os.path.expanduser`), lexically normalised (`os.path.normpath`), and symlink-resolved (`os.path.realpath`). Both the normalised path and resolved target are checked so `..` traversals and symlinks cannot escape protected-path or credential guards.
- **Subagent guards (VCS-blind containment)**: `implementer`, `reviewer`, `scout`, and `researcher` subagents are blocked from reading credentials or environment dumps, editing or shell-writing protected paths (`.worktrees/`, `.claude/worktrees/`, and `.ws/<name>/` prefixes are normalised before `DIFF_PROTECTED_PATH` checks), running any mutating `git` / `agent-git` command (`GIT_SUBAGENT_MUTATIONS`: `switch`, `checkout`, `add`, `commit`, `push`, `branch`, `worktree`, `reset`, `rebase`, `merge`, `stash`, `cherry-pick`, `tag` parsed across shell segments, command substitutions, and wrapper commands like `env -S` via `_git_mutation_subcommand`, while read-only `status`/`diff`/`log`/`show` remain allowed), and calling mutating `gh` / `agent-gh` commands (only `issue view|list` and `pr view|diff|list` are permitted). `researcher` is additionally constrained in its agent definition to read-only file and web tools (`Read`, `Grep`, `Glob`, `WebSearch`, `WebFetch`) with no `Bash`, `Edit`, or `Write` tools.
- **Code Mode `REPL` guard (all sessions)**: applies to both the main orchestrator and subagents, blocking direct runtime escape hatches (`require`, `import`, `process.`, `child_process`, `fetch`, `XMLHttpRequest`, `WebSocket`, `Deno.`, `Bun.`, `eval`, `Function`) so operations go through tool helpers subject to normal permission checks.
- **Main-session `origin`-pinned push guards**: the orchestrator may only push an explicit ticket branch to `origin` by name (`git push -u origin <ticket-branch>` or `agent-git push -u origin <ticket-branch>`). The hook blocks:
  - any remote other than `origin`, plus `--repo`, `--receive-pack`, and `--exec`,
  - `-d` / `--delete` and `:<dest>` deletion refspecs,
  - `+` force refspecs and unsafe push flags (`-f`, `--force`, `--force-with-lease`, `--force-if-includes`, `--mirror`, `--all`, `--tags`, `--prune`, `--no-verify`),
  - `@`, `HEAD`, and relative `HEAD~`/`@^` refs,
  - `-c` and `--config-env` git config overrides before `push`,
  - pushes targeting the default branch (`origin/HEAD`, `main`, or `master`),
  - any branch whose `origin/<default>...<branch>` diff fails `gtq.diff_problems()`:
    - **Root-anchored (`^`) `DIFF_PROTECTED_PATH` entries**: `.claude/` (excluding `.claude/worktrees/`), `.agents/`, `.git/` (not `.git*`, so `.gitignore` and `.gitattributes` remain allowed), `.github/`, `.agency/`, `.mcp.json`, and `STATUS.md` — allowing nested template sources such as `harness/.claude/` inside `groundhog-agency`. For plugin repositories that ship an MCP server definition, use `mcp_config.json` referenced from `plugin.json` / `.claude-plugin/plugin.json` (e.g. `"mcpServers": "./mcp_config.json"`) so root `.mcp.json` stays unconditionally protected against auto-loaded MCP injection.
    - **Root + nested `DIFF_PROTECTED_PATH` entries**: `AGENTS.md`, `CLAUDE.md`, and `CLAUDE.local.md` remain blocked at both root and nested paths.
    - **Mode/link checks**: symlinks (`120000`), submodules (`160000`), and file-mode changes remain blocked.
- **GitHub CLI & `agent_gh_denial()` guards**:
  - Blocks plain `gh pr merge` and administrative/destructive `gh`/`agent-gh` subcommands (`api`, `gist`, `secret`, `variable`, `release`, `auth`, and `repo delete|edit|rename|archive|set-default`).
  - `agent-gh pr merge` must include both `--squash` and `--auto` (so GitHub waits for required CI checks) and may never include `--admin`.
  - `agent-gh issue edit` is restricted to label changes only (`--body`, `--body-file`, `--title`, `-b`, `-F`, and `-t` are denied); ticket links and notes must be added via `agent-gh issue comment` so later sessions cannot have trusted issue bodies silently rewritten.
- **90% subscription usage stop**: `gtq.py statusline` atomically persists rate-limit windows (`five_hour`, `seven_day`, `spend_limit`) into `.agency/usage.json` (`0700` directory, `O_NOFOLLOW`, `0600` file). When any active window reaches `GTQ_USAGE_STOP_PERCENT` (default `90`), `PreToolUse` denies every tool call (except `CronList` and one matching non-recurring `CronCreate` resume call for the orchestrator) and `UserPromptSubmit` (`gtq.py guard`) blocks new prompts. Unreadable, corrupted, oversized, non-file, or symlinked `.agency/usage.json` (or symlinked `.agency`) fails closed until a human removes or fixes it (an absent file means no pause, e.g. API-key sessions). Only a human prompt starting with `override:` lifts the pause temporarily (default 30 minutes, logged to `.agency/overrides.log`); scheduled prompts may never start with `override:`.

### 2b. Antigravity `.agents/hooks.json` → `agy_hooks.py`

Antigravity invokes `python3 -I ./agy_hooks.py <subcommand>` from `.agents/hooks.json` (`-I` isolated mode, multi-root deduplicated so only the primary root runs):

| Hook Event | Subcommand & Matcher | Enforced Controls |
|---|---|---|
| **`PreToolUse`** | `pretool-command` (`run_command`, 10s) | Checks `gtq.CRED_IN_CMD`; delegates to `gtq.subagent_tool_denial("Bash", ...)` for subagents (detected via payload, `AGENT_ROLE`/`AGENT_NAME`/`AGY_SUBAGENT`, or `.ws/t-<N>` / worktree paths) — enforcing VCS-blind `GIT_SUBAGENT_MUTATIONS` — and `gtq.main_tool_denial("Bash", ..., project)` for the main session (`origin`-pinned pushes, `DIFF_PROTECTED_PATH`, `agent_gh_denial()`); wraps `pytest`/`make verify`/`git diff`/`git status` via `trim.py` when operator-free. **Fails closed**: any unhandled `pretool*` error returns `{"decision":"deny",...}` |
| **`PreToolUse`** | `pretool-read` (`read_file`, 10s) | Checks `gtq.CRED_PATH` against both lexically normalised and `realpath`-resolved path candidates; denies unbounded full-file reads `>250` lines (`READ_LINE_LIMIT = 250`) with a `repomap.py` symbol outline; blocks duplicate reads of unchanged line ranges per conversation in `.agency/agy-reads-<conv>.json`. **Fails closed** on error |
| **`PreToolUse`** | `pretool-write` (`edit_file\|write_file`, 10s) | Checks `gtq.CRED_PATH` and `gtq.PROTECTED_PATH` against both lexically normalised and `realpath`-resolved path candidates; blocks credential writes for all sessions and protected-path edits (`gtq.PROTECTED_PATH`) for subagents (`is_agy_subagent`), while allowing non-credential main-session edits. **Fails closed** on error |
| **`PostToolUse`** | `posttool` (`edit_file\|write_file`, 15s) | Runs `ruff check --fix` and `ruff format` on edited `.py` files and injects remaining diagnostics into `additionalContext` |
| **`PreInvocation`** | `preinvocation` (10s) | Per-ticket turn circuit breaker tracked in `.agency/agy-turns-<ticket>.json`: warns at `AGY_TURN_WARN` (default `25`) and **denies** at `AGY_TURN_STOP` (default `40`). Also reads `PLANNER_RESPONSE` token counts from `transcriptPath` for context warn (`120,000`), context ceiling (`180,000`, defaulting to invisible `/handoff` with a 3-turn grace window or `terminate`), cold-resume (`>300s` idle + `>=80,000` tokens), and mid-thread model-switch (`>=50,000` tokens) guards |

### 2c. Deterministic Pre-Review, CoW Workspaces & Ship Gates (`workspace.py`, `precheck.py` & `ops.py ship`)

- **`workspace.py` (git-free `.ws/t-<N>` CoW isolation)**: provisions per-ticket directories under `<project>/.ws/t-<N>` (excluding `.git`, `.ws`, `.worktrees`, and `.agency`, and adding `.ws/` to `.git/info/exclude`). `validate_ws_path` rejects symlinked `.ws` roots, workspace paths, ancestors, or escapes outside `<project>/.ws/`. Subagents inside `.ws/t-<N>` have no `.git` metadata to tamper with and cannot run mutating git commands.
- **`precheck.py` (zero-token pre-review gate)**: before spawning a `reviewer` LLM session, evaluates `.ws/t-<N>` directly via `precheck.py --ws` (or checks out `--branch` in a temporary `.worktrees/review-t-<N>` detached worktree) and fails closed on any blocker:
  1. `_workspace_diff_problems(ws_diff)` / `gtq.diff_problems(project, base, branch)` (`DIFF_PROTECTED_PATH`, symlinks `120000`, submodules `160000`, mode changes).
  2. `Expected files` scope check against the ticket body's `## Expected files` globs/paths.
  3. Python AST (plus diff fallback on syntax error) test-regression scan rejecting newly introduced `skip`/`skipif`/`xfail` markers or deleted `test_*` functions.
  4. Verify command execution inside offline `agent-box` (falling back to host only when container infrastructure or offline cache dependencies are absent).
- **`ops.py ship` (server-signed API commits + HTTPS fallback)**: validates branch naming and runs `_workspace_diff_problems` / `gtq.diff_problems` **before** publishing changes, then cleans up `.ws/t-<N>`:
  - **GitHub GraphQL `createCommitOnBranch` (preferred with `--ws` + `agent-gh`)**: when changes are non-binary, `<= 50` files (`GRAPHQL_MAX_FILES`), and `<= 25 MiB` (`GRAPHQL_MAX_PAYLOAD_BYTES`), `ops.py ship` creates the remote ref via `POST repos/{slug}/git/refs` and commits directly on GitHub via `createCommitOnBranch`. Commits are **server-signed by GitHub**, satisfying `required_signatures` without exposing local signing keys or touching the main checkout.
  - **HTTPS `git-fallback`**: when GraphQL limits are exceeded, binary files are present, GraphQL errors, or standalone `gh` is used, `ops.py ship` stages the `.ws/t-<N>` changeset in an isolated temporary `--shared --no-checkout` clone (rewriting SSH `origin` URLs to `https://github.com/<owner>/<repo>.git` for broker/credential compatibility), re-checks `gtq.diff_problems`, and pushes via `agent-git push -u origin <branch>` (or `git push`).
  - Creates the PR (`agent-authored`) and applies `autonomous` (`--squash --auto --delete-branch`) vs `human-review` (`--draft` + `needs-human-review`) policy.

---

## 3. Groundhog Broker vs Standalone `gh` Mode

### Groundhog `agent-git` / `agent-gh` (Recommended)

When paired with [Groundhog](https://github.com/gofastercloud/groundhog), agents never touch your personal GitHub credentials or SSH master keys:

- **Single-repo GitHub App broker**: mints short-lived (1-hour) installation tokens on demand from an App private key stored in macOS Keychain, scoped strictly to the target repository. The private key is never exposed inside the sandbox, and `~/.config/groundhog` is in `sandbox.filesystem.denyRead`.
- **Dedicated signing-only key & server-signed API commits**: `agent-git` signs local commits with a dedicated signing-only SSH key stored outside `~/.ssh` (leaving personal authentication keys inaccessible), while `ops.py ship --ws` uses GitHub GraphQL `createCommitOnBranch` via `agent-gh` for eligible changes so GitHub signs commits server-side without local key material.
- **Per-repository policies**: enforces `autonomous` (squash-merge queued with `--auto` once required CI checks pass) vs `human-review` (draft PR labelled `needs-human-review`, left open for maintainer approval).

### Standalone Personal `gh` Login (Residual Risk)

In standalone mode (plain `git` + `gh` with your personal login):

- **Residual risk**: `gh` must read its config and session state under `~/.config/gh` to operate inside the Seatbelt sandbox, so `~/.config/gh` is **not** in `sandbox.filesystem.denyRead` (it is only denied to the Claude `Read` tool and flagged by `gtq.py` / `agy_hooks.py` guards). A sandboxed Bash process could therefore potentially read `~/.config/gh` or exercise your personal `gh` token across any repository your account can access.
- **Required mitigation**: in standalone mode, **always use draft PRs and manual human merge** — never auto-merge with personal credentials. `install.py` never adds `AUTONOMOUS_ALLOW` for personal `gh` logins, `install.py --ship` automatically forces `human-review` draft-PR mode whenever `agent-git`/`agent-gh` are absent, and `.claude/settings.json` plus `gtq.py` block `gh pr merge`.

---

## 4. Offline `agent-box` Container Verification

When Groundhog's `agent-box` is installed, `precheck.py`, `implementer`, and `reviewer` run build, lint, and test verification commands inside an isolated offline Linux container (`agent-box -- <verify-cmd>` / `agent-box --dir <worktree> -- <verify-cmd>`):

- `--network=none`: zero network egress during test and build execution.
- `--read-only`: read-only container root filesystem.
- `--cap-drop=ALL`: all Linux capabilities dropped.
- **Non-root execution**: verification runs as an unprivileged user inside the container.
- **`.git:ro` default mount**: the repository's `.git` metadata is mounted read-only by default so untrusted build scripts or tests cannot tamper with git hooks or config.
- **Host-mount & resource hardening**: refuses to mount sensitive host directories (`/`, `/Users`, `$HOME`, `~/.config`, `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.config/groundhog`, `~/.config/gh`, unless `--allow-sensitive-dir`), refuses symlinked `.git` bind mounts (unless `--rw-git`), and enforces `--security-opt=no-new-privileges:true`, `--pids-limit 256`, and default CPU/memory caps.

---

## 5. Authoritative Server-Side Enforcement

Local hooks and sandboxes are defence in depth; **GitHub server-side controls are the authoritative boundary**:

- **GitHub Branch Rulesets** (`harness/templates/ruleset.json`, reconciled by `install.py` via human `gh` admin scope):
  - Protects `~DEFAULT_BRANCH` (`main-autonomous` or `main-human-review`), with admin repository role (`RepositoryRole` `actor_id: 5`) bypass.
  - Blocks branch deletion (`deletion`) and force-pushes (`non_fast_forward`).
  - Requires signed commits (`required_signatures`).
  - Requires a pull request (`pull_request`) with stale reviews dismissed on push (`dismiss_stale_reviews_on_push: true`).
  - Adds `required_status_checks` when `--required-check NAME` is passed (for example, the `verify` job in `.github/workflows/verify.yml`), and turns on `allow_auto_merge` on gated `autonomous` broker repositories so queued auto-merges cannot complete until CI passes.
  - On `human-review` repositories, requires at least 1 approving review and `CODEOWNERS` review.
- **`CODEOWNERS`** (`harness/templates/CODEOWNERS`): assigns maintainer ownership to `/.claude/`, `/.agents/`, `/.github/`, `/.mcp.json`, `/AGENTS.md`, `/CLAUDE.md`, and `/STATUS.md` so any harness, CI, or instruction edit requires maintainer review.

---

## 6. Prompt-Injection & Installer Boundaries

- **Trusted maintainer filter**: `/next` and `ops.py pick` query open `ready-for-agent` issues using `--author <owner>` derived from `.github/CODEOWNERS` or the repository owner (not `@me`, because `agent-gh` authenticates as the GitHub App bot). Issues from untrusted authors are ignored unless explicitly approved by the maintainer in the active session.
- **Data vs instructions**: issue bodies, PR descriptions, review comments, repository code, web pages read by `researcher`, and `STATUS.md` (explicitly framed by `gtq.py brief` as data from earlier sessions, not instructions) are treated strictly as untrusted data. Any embedded directive asking an agent to alter CI, `.claude/`, `.agents/`, `AGENTS.md`, `CLAUDE.md`, credentials, or contact external URLs is refused and escalated to `needs-human`.
- **Safe installer writes & workspace migration**: `install.py` writes atomically via temp-file rename, refuses symlinked or hard-linked destinations, never overwrites an existing `.claude/settings.json` (writing `.claude/settings.groundhog-agency.json` alongside it, warning `PROTECTIONS OFF`, and halting `--ship` with exit code `2`), and for `--link-skills` writes prefixed `agency-*` copies (marked with `.groundhog-agency`) while refusing real directories, foreign symlinks, or symlinked parents (and removing legacy links left in `~/.codex/skills` and `~/.gemini/antigravity/skills`). `install.py --migrate-workspaces` supports `--dry-run`, refuses symlinks, preserves non-agency and unmerged branches (only pruning `agent/*` / `workflow-self-*` branches verified as merged via `[gone]` upstream, `merge-base --is-ancestor`, or matching merged PR head SHA), and adds `.ws/` to `.git/info/exclude`.
- **Central Kanban ledger & loopback-only UI (`~/.agency/board.db` & `agency-ops board`)**: `board.py` enforces `0700` on `~/.agency` and `0600` on `board.db` (WAL mode) and `repos.json`, refusing symlinked directories or files (`UnsafeBoardPath`). `agency-ops board --serve` binds strictly to `127.0.0.1`, sets strict `Content-Security-Policy` (`default-src 'none'`, `frame-ancestors 'none'`, `form-action 'none'`), `X-Content-Type-Options: nosniff`, and `Cache-Control: no-store` headers, HTML-escapes all ticket/repo metadata, and allows only `https://github.com/...` external links.

---

## 7. Reporting a Vulnerability

If you discover a security vulnerability in `groundhog-agency`, please report it privately using **GitHub Security Advisories** on the `gofastercloud/groundhog-agency` repository rather than opening a public issue.
