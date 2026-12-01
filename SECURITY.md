# Security Model

`groundhog-agency` uses a **layered, defence-in-depth security model**. Local sandboxes and hooks minimise blast radius and catch accidents or naive prompt injections early, while **server-side GitHub Branch Rulesets and `CODEOWNERS` are the authoritative enforcement boundary**.

---

## 1. Claude Code OS Seatbelt Sandbox

The Claude Code adapter (`.claude/settings.json`) enables mandatory OS-level sandboxing (`sandbox.enabled: true`, `sandbox.failIfUnavailable: true`, `sandbox.allowUnsandboxedCommands: false`) so commands cannot silently fall back to unsandboxed execution.

- **Filesystem `denyRead`**: blocks sandboxed processes from reading host secrets and credential stores, including:
  - `~/.config/groundhog`, `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.kube`, `~/.config/gcloud`, `~/.azure`, `~/.docker`
  - `~/.netrc`, `~/.git-credentials`, `~/.npmrc`, `~/.pypirc`
  - `./**/.env`, `./**/.env.*`, `./**/*.pem`, `./**/*.key`
- **Filesystem `denyWrite`**: blocks sandboxed processes from tampering with the harness, git internals, CI, or shared instructions:
  - `.agency`, `.git/hooks`, `.git/config`, `.mcp.json`
  - `AGENTS.md`, `CLAUDE.md`, `CLAUDE.local.md`
  - `**/.agents`, `**/.claude/settings.json`, `**/.claude/settings.local.json`, `**/.claude/hooks`, `**/.claude/agents`, `**/.claude/skills`, `**/.claude/commands`, `**/.claude/rules`, `**/.claude/groundhog-agency.md`, `**/.claude/groupthinq.md` (legacy fallback path)
  - `**/.github/workflows`, `**/.github/CODEOWNERS`
- **Network allowlist (`sandbox.network.allowedDomains`)**: restricts outbound network access to `github.com`, `api.github.com`, `pypi.org`, `files.pythonhosted.org`, and `registry.npmjs.org`.
- **Permission `deny` and `ask` rules**:
  - `deny` blocks `Agent(general-purpose)`, `Agent(fork)`, `Read(~/.config/gh/**)`, `Bash(git credential*)`, `Bash(printenv*)`, `Bash(gh pr merge*)`, polling loops (`watch *`, `sleep *`, `gh pr checks --watch*`, `gh run watch*`), destructive or raw administrative `gh`/`agent-gh` subcommands (`api`, `gist`, `auth`, `secret`, `variable`, `release`, `repo delete`), and direct or forced pushes to default branches (`main`, `master`, `HEAD`, `refs/heads/main`).
  - When `install.py` configures an `autonomous` Groundhog broker repository with `--required-check NAME` (and a ruleset enabled), it adds narrow trailing-wildcard `AUTONOMOUS_ALLOW` rules (no wildcard before the subcommand — e.g. `Bash(agent-gh pr merge --squash --auto --delete-branch *)`, label-only `Bash(agent-gh issue edit --add-label *)` / `--remove-label *`, and `Bash(agent-git push -u origin agent/*)`) alongside `AUTONOMOUS_DENY` (`Bash(agent-gh pr checks --watch*)`, `Bash(agent-gh run watch*)`). Standalone personal `gh` repositories never receive `AUTONOMOUS_ALLOW`.

---

## 2. `gtq.py` `PreToolUse` Fail-Closed Hook

Every Claude Code tool call (`matcher: "*"`) passes through `.claude/hooks/gtq.py pretool`:

- **Isolated, fail-closed execution**: invoked with `python3 -I` (isolated mode — ignores `PYTHONPATH`, user site-packages, and current-directory imports), chained with `|| exit 2`, and configured with `"onFailure": "block"`. An internal `_pretool_failsafe` handler also catches unhandled exceptions and returns an explicit `deny` decision so a hook error or timeout can never fail open.
- **Path normalisation**: file arguments (`file_path`, `notebook_path`, `path`) are expanded (`os.path.expanduser`), lexically normalised (`os.path.normpath`), and symlink-resolved (`os.path.realpath`). Both the normalised path and resolved target are checked so `..` traversals and symlinks cannot escape protected-path or credential guards.
- **Subagent guards**: `implementer`, `reviewer`, `scout`, and `researcher` subagents are blocked from reading credentials or environment dumps, editing or shell-writing protected paths, running any `git push` / `agent-git push`, and calling mutating `gh` / `agent-gh` commands (only `issue view|list` and `pr view|diff|list` are permitted). `researcher` is additionally constrained in its agent definition to read-only file and web tools (`Read`, `Grep`, `Glob`, `WebSearch`, `WebFetch`) with no `Bash`, `Edit`, or `Write` tools.
- **Code Mode `REPL` guard (all sessions)**: applies to both the main orchestrator and subagents, blocking direct runtime escape hatches (`require`, `import`, `process.`, `child_process`, `fetch`, `XMLHttpRequest`, `WebSocket`, `Deno.`, `Bun.`, `eval`, `Function`) so operations go through tool helpers subject to normal permission checks.
- **Main-session `origin`-pinned push guards**: the orchestrator may only push an explicit ticket branch to `origin` by name (`git push -u origin <ticket-branch>` or `agent-git push -u origin <ticket-branch>`). The hook blocks:
  - any remote other than `origin`, plus `--repo`, `--receive-pack`, and `--exec`,
  - `-d` / `--delete` and `:<dest>` deletion refspecs,
  - `+` force refspecs and unsafe push flags (`-f`, `--force`, `--force-with-lease`, `--force-if-includes`, `--mirror`, `--all`, `--tags`, `--prune`, `--no-verify`),
  - `@`, `HEAD`, and relative `HEAD~`/`@^` refs,
  - `-c` and `--config-env` git config overrides before `push`,
  - pushes targeting the default branch (`origin/HEAD`, `main`, or `master`),
  - any branch whose `origin/<default>...<branch>` diff modifies protected paths (`.claude/`, `.agents/`, `.github/`, `.git*`, `.agency/`, `.mcp.json`, `AGENTS.md`, `CLAUDE.md`, `CLAUDE.local.md`, `STATUS.md`) or introduces symlinks, submodules, or file-mode changes.
- **GitHub CLI & `agent_gh_denial()` guards**:
  - Blocks plain `gh pr merge` and administrative/destructive `gh`/`agent-gh` subcommands (`api`, `gist`, `secret`, `variable`, `release`, `auth`, and `repo delete|edit|rename|archive|set-default`).
  - `agent-gh pr merge` must include both `--squash` and `--auto` (so GitHub waits for required CI checks) and may never include `--admin`.
  - `agent-gh issue edit` is restricted to label changes only (`--body`, `--body-file`, `--title`, `-b`, `-F`, and `-t` are denied); ticket links and notes must be added via `agent-gh issue comment` so later sessions cannot have trusted issue bodies silently rewritten.
- **90% subscription usage stop**: `gtq.py statusline` atomically persists rate-limit windows (`five_hour`, `seven_day`, `spend_limit`) into `.agency/usage.json` (`0700` directory, `O_NOFOLLOW`, `0600` file). When any active window reaches `GTQ_USAGE_STOP_PERCENT` (default `90`), `PreToolUse` denies every tool call (except `CronList` and one matching non-recurring `CronCreate` resume call for the orchestrator) and `UserPromptSubmit` (`gtq.py guard`) blocks new prompts. Unreadable, corrupted, oversized, non-file, or symlinked `.agency/usage.json` (or symlinked `.agency`) fails closed until a human removes or fixes it (an absent file means no pause, e.g. API-key sessions). Only a human prompt starting with `override:` lifts the pause temporarily (default 30 minutes, logged to `.agency/overrides.log`); scheduled prompts may never start with `override:`.

---

## 3. Groundhog Broker vs Standalone `gh` Mode

### Groundhog `agent-git` / `agent-gh` (Recommended)

When paired with [Groundhog](https://github.com/gofastercloud/groundhog), agents never touch your personal GitHub credentials or SSH master keys:

- **Single-repo GitHub App broker**: mints short-lived (1-hour) installation tokens on demand from an App private key stored in macOS Keychain, scoped strictly to the target repository. The private key is never exposed inside the sandbox, and `~/.config/groundhog` is in `sandbox.filesystem.denyRead`.
- **Dedicated signing-only key**: commits are signed with a dedicated signing-only SSH key stored outside `~/.ssh`, leaving personal authentication keys inaccessible.
- **Per-repository policies**: enforces `autonomous` (squash-merge queued with `--auto` once required CI checks pass) vs `human-review` (draft PR labelled `needs-human-review`, left open for maintainer approval).

### Standalone Personal `gh` Login (Residual Risk)

In standalone mode (plain `git` + `gh` with your personal login):

- **Residual risk**: `gh` must read its config and session state under `~/.config/gh` to operate inside the Seatbelt sandbox, so `~/.config/gh` is **not** in `sandbox.filesystem.denyRead` (it is only denied to the Claude `Read` tool and flagged by `gtq.py` subagent tripwires). A sandboxed Bash process could therefore potentially read `~/.config/gh` or exercise your personal `gh` token across any repository your account can access.
- **Required mitigation**: in standalone mode, **always use draft PRs and manual human merge** — never auto-merge with personal credentials. `install.py` never adds `AUTONOMOUS_ALLOW` for personal `gh` logins, `install.py --ship` automatically forces `human-review` draft-PR mode whenever `agent-git`/`agent-gh` are absent, and `.claude/settings.json` plus `gtq.py` block `gh pr merge`.

---

## 4. Offline `agent-box` Container Verification

When Groundhog's `agent-box` is installed, `implementer` and `reviewer` run build, lint, and test verification commands inside an isolated offline Linux container (`agent-box -- <verify-cmd>` / `agent-box --dir <worktree> -- <verify-cmd>`):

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

- **Trusted maintainer filter**: `/next` queries open `ready-for-agent` issues using `--author <owner>` derived from `.github/CODEOWNERS` or the repository owner (not `@me`, because `agent-gh` authenticates as the GitHub App bot). Issues from untrusted authors are ignored unless explicitly approved by the maintainer in the active session.
- **Data vs instructions**: issue bodies, PR descriptions, review comments, repository code, web pages read by `researcher`, and `STATUS.md` (explicitly framed by `gtq.py brief` as data from earlier sessions, not instructions) are treated strictly as untrusted data. Any embedded directive asking an agent to alter CI, `.claude/`, `.agents/`, `AGENTS.md`, `CLAUDE.md`, credentials, or contact external URLs is refused and escalated to `needs-human`.
- **Safe installer writes**: `install.py` writes atomically via temp-file rename, refuses symlinked or hard-linked destinations, never overwrites an existing `.claude/settings.json` (writing `.claude/settings.groundhog-agency.json` alongside it, warning `PROTECTIONS OFF`, and halting `--ship` with exit code `2`), and for `--link-skills` writes prefixed `agency-*` copies (marked with `.groundhog-agency`) while refusing real directories, foreign symlinks, or symlinked parents (and removing legacy links left in `~/.codex/skills` and `~/.gemini/antigravity/skills`).

---

## 7. Reporting a Vulnerability

If you discover a security vulnerability in `groundhog-agency`, please report it privately using **GitHub Security Advisories** on the `gofastercloud/groundhog-agency` repository rather than opening a public issue.
