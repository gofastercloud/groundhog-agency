# groundhog-agency

A minimal, **standalone**, vendor-agnostic, cost-aware autonomous software-agency harness for **Claude Code**, **Antigravity**, and **Codex**.

Works out of the box with plain `git` + `gh` (Python 3.9+ stdlib only, zero external runtime dependencies), and seamlessly upgrades to [Groundhog](https://github.com/gofastercloud/groundhog)'s `agent-git`/`agent-gh` GitHub App broker and offline `agent-box` containers when installed.

```
/spec <idea>      → consults ~/.agency-kb → grills → spec issue + vertical-slice tickets
/next / /next-all → implementer (worktree) → fresh-context reviewer (+ visual checks) → PR
/full-auto <idea> → opt-in one-shot: spec → tickets → /next-all → /retro
/retro            → distils patterns, libraries & pitfalls into ~/.agency-kb (BM25 search)
/handoff          → STATUS.md (≤40 lines) → start fresh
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
| `/spec <idea>` | Consults `~/.agency-kb`, grills requirements, creates a `spec` issue + small vertical-slice tickets, and links them via comment |
| `/next [N]` | Syncs `main`, checks queued PRs for failed checks, claims up to `N` (default 2, max 3) unblocked file-disjoint tickets → `implementer` → fresh-context `reviewer` (+ visual checks) → PR (and queued `--auto` squash-merge on autonomous repos) |
| `/next-all [max]` | Drains the `ready-for-agent` backlog batch-by-batch until empty, blocked, or capped |
| `/full-auto <idea>` | Opt-in, user-invoked one-shot pipeline (`disable-model-invocation` + Codex `allow_implicit_invocation: false`): KB + scout → spec + tickets → `/next-all` → `/retro` |
| `/architect [path]` | Surveys git-churn hotspots for shallow modules and deepening refactor candidates (read-only; explicit user invocation only) |
| `/frontend-design <brief>` | Vendor-agnostic anti-slop UI, typography, layout, and desktop + mobile screenshot verification rules (Google DeepMind `demolab`-derived; **auto-applied** on UI tickets) |
| `/research <question>` | Budgeted parallel primary-source research using `researcher` (`WebSearch`/`WebFetch`, read-only, no `Bash`) and `scout`, with straggler cancellation |
| `/retro [scope]` | Distils PRs and `.agency/verdicts.csv` into `~/.agency-kb/` notes and suggests `AGENTS.md` updates |
| `/handoff` | Rewrites `STATUS.md` (≤40 lines), records daily spend, and prepares a clean context reset |

## Allowlist-Friendly CLI Wrappers

When invoking Groundhog or agency tools inside an agent session, run bare, standalone wrappers — `agent-git`, `agent-gh`, `agency-kb`, `agency-gtq`, `agency-install`, and `make verify` — with **no pipes, `&&` chains, inline `VAR=` prefixes, or full paths** so tool-approval prefix matching stays active and avoids unnecessary prompts. See [USAGE.md](USAGE.md#3-allowlist-friendly-cli-wrappers) for examples.

## What's Included

| Component | Path | Purpose |
|---|---|---|
| **Vendor-agnostic core** | `.agents/{orchestrator.md,roles,skills,kb.py,gtq.py}`, `AGENTS.md` | Shared 9 skills (plus Codex `agents/openai.yaml` metadata), 4 role contracts (`implementer`, `reviewer`, `scout`, `researcher`), and standalone `kb.py`/`gtq.py` tools for Claude Code, Antigravity, and Codex |
| **Claude Code adapter** | `.claude/{agents,skills,hooks,settings.json,groundhog-agency.md}`, `CLAUDE.md` (`@AGENTS.md`) | Cost controls, OS Seatbelt sandbox, fail-closed `pretool` guard, 90% usage stop, and spend ledger (retains legacy `.claude/groupthinq.md` and `<!-- groupthinQ:start -->` fallbacks) |
| **Second-brain KB** | `.agents/kb.py` / `.claude/hooks/kb.py` (`agency-kb`) | Offline Okapi BM25 search across `~/.agency-kb/` Markdown notes (`pattern`, `library`, `pitfall`, `retro`) |
| **Factory metrics** | `.agents/gtq.py` / `.claude/hooks/gtq.py` (`agency-gtq`) | `verdict`, `metrics`, and `report`: first-pass reviewer rate, retry recovery, escalations, and cost per ticket |
| **Live dashboard** | `.claude/hooks/dash.py up` (`agency-dash`) | tmux split with Claude Code or Codex alongside usage bars, tickets, agents, worktrees, and spend |
| **CI verification** | `.github/workflows/verify.yml` | Runs `ruff format --check .`, `ruff check .`, `pyright`, and `pytest` (`verify` job) for CI + gated auto-merge |
| **Security documentation** | [SECURITY.md](SECURITY.md) | Sandbox, `PreToolUse` guard, GitHub App broker vs standalone risk, `agent-box`, rulesets, and prompt-injection boundaries |

## Develop

```bash
uv sync && make verify    # ruff format, ruff check, pyright, pytest
```

MIT licensed — see [LICENSE](LICENSE).
