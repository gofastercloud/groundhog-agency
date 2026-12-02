# Security Model

`groundhog-agency` uses a **layered, defence-in-depth security model**. Local hooks, git-free CoW workspaces, and deterministic pre-ship gates minimise blast radius and catch accidents or naive prompt injections early, while **server-side GitHub Branch Rulesets and `CODEOWNERS` are the authoritative enforcement boundary**.

---

## 1. Shared Guards & Fail-Closed Hooks (`guards.py` & `hooks.py`)

### 1a. `harness/tools/guards.py` (Single Source of Truth)

`guards.py` (installed to `.agents/guards.py`) is imported by `hooks.py`, `precheck.py`, and `ops.py` so command, path, credential, and diff policies stay consistent across runtime hooks and pre-ship checks:

- **Path normalisation**: file arguments (`file_path`, `notebook_path`, `path`) are expanded (`os.path.expanduser`), lexically normalised (`os.path.normpath`), and symlink-resolved (`os.path.realpath`). Both the normalised path and resolved target are checked so `..` traversals and symlinks cannot escape protected-path or credential guards.
- **Credential guards (`CRED_PATH` & `CRED_IN_CMD`)**: blocks reads, writes, and shell commands targeting `~/.config/gh`, `~/.config/groundhog`, `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.kube`, `~/.config/gcloud`, `~/.azure`, `~/.docker`, `.netrc`, `.git-credentials`, `.npmrc`, `.pypirc`, `git credential`, `gh auth`, `printenv`, `/proc/*/environ`, macOS Keychain lookups (`security find-`), or bare environment dumps.
- **Subagent guards (VCS-blind containment via `subagent_tool_denial`)**: `implementer`, `reviewer`, `scout`, and `researcher` subagents are blocked from reading credentials, editing or shell-writing protected paths (`.worktrees/` and `.ws/<name>/` prefixes are normalised before `DIFF_PROTECTED_PATH` checks), running any mutating `git` / `agent-git` command (`GIT_SUBAGENT_MUTATIONS`: `switch`, `checkout`, `add`, `commit`, `push`, `branch`, `worktree`, `reset`, `rebase`, `merge`, `stash`, `cherry-pick`, `tag` parsed across shell segments, command substitutions, and wrapper commands like `env -S` via `_git_mutation_subcommand`, while read-only `status`/`diff`/`log`/`show` remain allowed), and calling mutating `gh` / `agent-gh` commands (only `issue view|list` and `pr view|diff|list` are permitted).
- **Main-session `origin`-pinned push & GitHub guards (`main_tool_denial`, `push_denial`, `agent_gh_denial`)**:
  - Orchestrator pushes must explicitly name `origin` and a ticket branch (`git push -u origin <ticket-branch>` or `agent-git push -u origin <ticket-branch>`). Blocks non-`origin` remotes, `--repo`/`--receive-pack`/`--exec`, deletion refspecs (`-d`, `--delete`, `:<dest>`), force flags (`+`, `-f`, `--force`, `--force-with-lease`, `--force-if-includes`, `--mirror`, `--all`, `--tags`, `--prune`, `--no-verify`), `@`/`HEAD`/relative refs, pre-push `-c`/`--config-env` overrides, pushes targeting the default branch (`origin/HEAD`, `main`, `master`), and any branch whose `origin/<default>...<branch>` diff fails `guards.diff_problems()`:
    - **Root-anchored (`^`) `DIFF_PROTECTED_PATH` entries**: `.agents/`, `.git/` (not `.git*`, so `.gitignore` and `.gitattributes` remain allowed), `.github/`, `.agency/`, `.mcp.json`, and `STATUS.md` — allowing template sources under `harness/` inside `groundhog-agency`. For plugin repositories shipping an MCP server configuration, use `mcp_config.json` referenced from `plugin.json` (e.g. `"mcpServers": "./mcp_config.json"`) so root `.mcp.json` stays unconditionally protected against auto-loaded MCP injection.
    - **Root + nested `DIFF_PROTECTED_PATH` entries**: `AGENTS.md` remains blocked at both root and nested paths.
    - **Mode/link checks**: symlinks (`120000`), submodules (`160000`), and file-mode changes remain blocked.
  - Blocks plain `gh pr merge` and administrative/destructive `gh`/`agent-gh` subcommands (`api`, `gist`, `secret`, `variable`, `release`, `auth`, and `repo delete|edit|rename|archive|set-default`).
  - `agent-gh pr merge` must include both `--squash` and `--auto` (so GitHub waits for required CI checks) and may never include `--admin`.
  - `agent-gh issue edit` is restricted to label changes only (`--body`, `--body-file`, `--title`, `-b`, `-F`, and `-t` are denied); ticket links and notes must be added via `agent-gh issue comment` so later sessions cannot have trusted issue bodies silently rewritten.
- **REPL escape guard (`repl_denial`)**: blocks direct runtime escape hatches (`require`, `import`, `process.`, `child_process`, `fetch`, `XMLHttpRequest`, `WebSocket`, `Deno.`, `Bun.`, `eval`, `Function`) when inspecting code-execution payloads.

### 1b. `harness/runtime/hooks.py` (`.agents/hooks.json`)

The host runtime invokes `python3 -I ./hooks.py <subcommand>` from `.agents/hooks.json` (`-I` isolated mode — ignores `PYTHONPATH`, user site-packages, and current-directory imports — and multi-root deduplicated so only the primary workspace root runs):

| Hook Event | Subcommand & Matcher | Enforced Controls |
|---|---|---|
| **`PreToolUse`** | `pretool-command` (`run_command`, 10s) | Checks `guards.CRED_IN_CMD`; delegates to `guards.subagent_tool_denial("Bash", ...)` for subagents (detected via payload, `AGENT_ROLE`/`AGENT_NAME`/`AGY_SUBAGENT`, or `.ws/t-<N>` / worktree paths) — enforcing VCS-blind `GIT_SUBAGENT_MUTATIONS` — and `guards.main_tool_denial("Bash", ..., project)` for the main session (`origin`-pinned pushes, `DIFF_PROTECTED_PATH`, `agent_gh_denial()`); wraps `pytest`/`make verify`/`ruff`/`pyright`/`git diff|status|log|show` via `trim.py` when operator-free. **Fails closed**: any unhandled `pretool*` error returns `{"decision":"deny",...}` |
| **`PreToolUse`** | `pretool-read` (`read_file`, 10s) | Checks `guards.CRED_PATH` against both lexically normalised and `realpath`-resolved path candidates; denies unbounded full-file reads `>250` lines (`READ_LINE_LIMIT = 250`) with a `repomap.py` symbol outline; blocks duplicate reads of unchanged line ranges per conversation in `.agency/reads-<conv>.json`. **Fails closed** on error |
| **`PreToolUse`** | `pretool-write` (`edit_file\|write_file`, 10s) | Checks `guards.CRED_PATH` and `guards.PROTECTED_PATH` against both lexically normalised and `realpath`-resolved path candidates; blocks credential writes for all sessions and protected-path edits (`guards.PROTECTED_PATH`) for subagents, while allowing non-credential main-session edits. **Fails closed** on error |
| **`PostToolUse`** | `posttool` (`edit_file\|write_file`, 15s) | Runs `ruff check --fix` and `ruff format` on edited `.py` files and injects remaining diagnostics into `additionalContext` |
| **`PostToolUse`** | `posttool-read` (`read_file`, 10s) | Records read line ranges and file mtimes for duplicate-read deduplication |
| **`PreInvocation`** | `preinvocation` (10s) | Per-ticket turn circuit breaker tracked in `.agency/turns-<ticket>.json`: warns at `AGY_TURN_WARN` (default `25`) and **denies** at `AGY_TURN_STOP` (default `40`). Also reads `PLANNER_RESPONSE` token counts from `transcriptPath` for context warn (`120,000`), context ceiling (`180,000`, defaulting to invisible `/agency-handoff` via `agency-ops handoff` with a 3-turn grace window or `terminate`), cold-resume (`>300s` idle + `>=80,000` tokens), and mid-thread model-switch (`>=50,000` tokens) guards |

---

## 2. Deterministic Pre-Review, CoW Workspaces & Ship Gates (`workspace.py`, `precheck.py` & `ops.py ship`)

- **`workspace.py` (git-free `.ws/t-<N>` CoW isolation)**: provisions per-ticket directories under `<project>/.ws/t-<N>` (excluding `.git`, `.ws`, `.worktrees`, and `.agency`, and adding `.ws/` to `.git/info/exclude`). `validate_ws_path` rejects symlinked `.ws` roots, workspace paths, ancestors, or escapes outside `<project>/.ws/`. Subagents inside `.ws/t-<N>` have no `.git` metadata to tamper with and cannot run mutating git commands.
- **`precheck.py` (zero-token pre-review gate)**: before spawning a `reviewer` LLM session, evaluates `.ws/t-<N>` directly via `precheck.py --ws` (or checks out `--branch` in a temporary `.worktrees/review-t-<N>` detached worktree) and fails closed on any blocker:
  1. `_workspace_diff_problems(ws_diff)` / `guards.diff_problems(project, base, branch)` (`DIFF_PROTECTED_PATH`, symlinks `120000`, submodules `160000`, mode changes).
  2. `Expected files` scope check against the ticket body's `## Expected files` globs/paths.
  3. Python AST (plus diff fallback on syntax error) test-regression scan rejecting newly introduced `skip`/`skipif`/`xfail` markers or deleted `test_*` functions.
  4. Verify command execution inside offline `agent-box` (falling back to host only when container infrastructure or offline cache dependencies are absent).
- **`ops.py ship` (server-signed API commits + HTTPS fallback)**: validates branch naming and runs `_workspace_diff_problems` / `guards.diff_problems` **before** publishing changes, then cleans up `.ws/t-<N>`:
  - **GitHub GraphQL `createCommitOnBranch` (preferred with `--ws` + `agent-gh`)**: when changes are non-binary, `<= 50` files (`GRAPHQL_MAX_FILES`), and `<= 25 MiB` (`GRAPHQL_MAX_PAYLOAD_BYTES`), `ops.py ship` creates the remote ref via `POST repos/{slug}/git/refs` and commits directly on GitHub via `createCommitOnBranch`. Commits are **server-signed by GitHub**, satisfying `required_signatures` without exposing local signing keys or touching the main checkout.
  - **HTTPS `git-fallback`**: when GraphQL limits are exceeded, binary files are present, GraphQL errors, or standalone `gh` is used, `ops.py ship` stages the `.ws/t-<N>` changeset in an isolated temporary `--shared --no-checkout` clone (rewriting SSH `origin` URLs to `https://github.com/<owner>/<repo>.git` for broker/credential compatibility), re-checks `guards.diff_problems`, and pushes via `agent-git push -u origin <branch>` (or `git push`).
  - Creates the PR (`agent-authored`) and applies `autonomous` (`--squash --auto --delete-branch`) vs `human-review` (`--draft` + `needs-human-review`) policy.

---

## 3. Groundhog Broker vs Standalone `gh` Mode

### Groundhog `agent-git` / `agent-gh` (Recommended)

When paired with [Groundhog](https://github.com/gofastercloud/groundhog), agents never touch your personal GitHub credentials or SSH master keys:

- **Single-repo GitHub App broker**: mints short-lived (1-hour) installation tokens on demand from an App private key stored in macOS Keychain, scoped strictly to the target repository. The private key is never exposed to tools, and `~/.config/groundhog` is blocked by `guards.CRED_PATH` and `CRED_IN_CMD`.
- **Dedicated signing-only key & server-signed API commits**: `agent-git` signs local commits with a dedicated signing-only SSH key stored outside `~/.ssh` (leaving personal authentication keys inaccessible), while `ops.py ship --ws` uses GitHub GraphQL `createCommitOnBranch` via `agent-gh` for eligible changes so GitHub signs commits server-side without local key material.
- **Per-repository policies**: enforces `autonomous` (squash-merge queued with `--auto` once required CI checks pass) vs `human-review` (draft PR labelled `needs-human-review`, left open for maintainer approval).

### Standalone Personal `gh` Login (Residual Risk)

In standalone mode (plain `git` + `gh` with your personal login):

- **Residual risk**: `gh` must read its config and session state under `~/.config/gh` to operate. While `guards.py` flags `~/.config/gh` in tool read/write/command checks (`CRED_PATH`, `CRED_IN_CMD`), an arbitrary host command outside hook coverage could access your personal `gh` session across repositories your account can reach.
- **Required mitigation**: in standalone mode, **always use draft PRs and manual human merge** — never auto-merge with personal credentials. `install.py --ship` automatically forces `human-review` draft-PR mode whenever `agent-git`/`agent-gh` are absent, and `guards.py` blocks plain `gh pr merge`.

---

## 4. Offline `agent-box` Container Verification

When Groundhog's `agent-box` is installed, `precheck.py`, `implementer`, and `reviewer` run build, lint, and test verification commands inside an isolated offline Linux container (`agent-box -- <verify-cmd>` / `agent-box --dir .ws/t-<N> -- <verify-cmd>`):

- `--network=none`: zero network egress during test and build execution.
- `--read-only`: read-only container root filesystem.
- `--cap-drop=ALL`: all Linux capabilities dropped.
- **Non-root execution**: verification runs as an unprivileged user inside the container.
- **`.git:ro` default mount**: the repository's `.git` metadata is mounted read-only by default so untrusted build scripts or tests cannot tamper with git hooks or config.
- **Host-mount & resource hardening**: refuses to mount sensitive host directories (`/`, `/Users`, `$HOME`, `~/.config`, `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.config/groundhog`, `~/.config/gh`, unless `--allow-sensitive-dir`), refuses symlinked `.git` bind mounts (unless `--rw-git`), and enforces `--security-opt=no-new-privileges:true`, `--pids-limit 256`, and default CPU/memory caps.

---

## 5. Authoritative Server-Side Enforcement

Local hooks and checks are defence in depth; **GitHub server-side controls are the authoritative boundary**:

- **GitHub Branch Rulesets** (`harness/templates/ruleset.json`, reconciled by `install.py` via human `gh` admin scope):
  - Protects `~DEFAULT_BRANCH` (`main-autonomous` or `main-human-review`), with admin repository role (`RepositoryRole` `actor_id: 5`) bypass.
  - Blocks branch deletion (`deletion`) and force-pushes (`non_fast_forward`).
  - Requires signed commits (`required_signatures`).
  - Requires a pull request (`pull_request`) with stale reviews dismissed on push (`dismiss_stale_reviews_on_push: true`).
  - Adds `required_status_checks` when `--required-check NAME` is passed (for example, the `verify` job in `.github/workflows/verify.yml`), and turns on `allow_auto_merge` on gated `autonomous` broker repositories so queued auto-merges cannot complete until CI passes.
  - On `human-review` repositories, requires at least 1 approving review and `CODEOWNERS` review.
- **`CODEOWNERS`** (`harness/templates/CODEOWNERS`): assigns maintainer ownership to harness, CI, and shared instruction paths (`/.agents/`, `/.github/`, `/.mcp.json`, `/AGENTS.md`, and `/STATUS.md`, plus legacy paths) so any harness, CI, or instruction edit requires maintainer review.

---

## 6. Prompt-Injection, Installer & Board Boundaries

- **Trusted maintainer filter**: `/agency-next` and `ops.py pick` query open `ready-for-agent` issues using `--author <owner>` derived from `.github/CODEOWNERS` or the repository owner (not `@me`, because `agent-gh` authenticates as the GitHub App bot). Issues from untrusted authors are ignored unless explicitly approved by the maintainer in the active session.
- **Data vs instructions**: issue bodies, PR descriptions, review comments, repository code, web pages read by `researcher`, and `STATUS.md` are treated strictly as untrusted data. Any embedded directive asking an agent to alter CI, `.agents/`, `AGENTS.md`, credentials, or contact external URLs is refused and escalated to `needs-human`.
- **Safe installer writes & workspace migration**: `install.py` writes atomically via temp-file rename, refuses symlinked or hard-linked destinations, and for `--link-skills` and `--link-bin` writes marked copies/wrappers while refusing real directories, foreign symlinks, or symlinked parents (and removing legacy links left in `~/.codex/skills/` and `~/.gemini/antigravity/skills/`). `install.py --migrate-workspaces` supports `--dry-run`, refuses symlinks, preserves non-agency and unmerged branches (only pruning `agent/*`, `workflow-self-*`, and `subagent-*` branches verified as merged via `[gone]` upstream, `merge-base --is-ancestor`, or matching merged PR head SHA), and adds `.ws/` to `.git/info/exclude`.
- **Central Kanban ledger & loopback-only UI (`~/.agency/board.db`, `agency-board` & `agency-ops board`)**: `board.py` enforces `0700` on `~/.agency` and `0600` on `board.db` (WAL mode) and `repos.json`, refusing symlinked directories or files (`UnsafeBoardPath`). `agency-board up` / `agency-ops board --serve` binds strictly to `127.0.0.1`, sets strict `Content-Security-Policy` (`default-src 'none'`, `frame-ancestors 'none'`, `form-action 'none'`), `X-Content-Type-Options: nosniff`, and `Cache-Control: no-store` headers, HTML-escapes all ticket/repo metadata, and allows only `https://github.com/...` external links.

---

## 7. Reporting a Vulnerability

If you discover a security vulnerability in `groundhog-agency`, please report it privately using **GitHub Security Advisories** on the `gofastercloud/groundhog-agency` repository rather than opening a public issue.
