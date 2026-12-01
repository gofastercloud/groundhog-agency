
<!-- groundhog-agency:start -->
## Groundhog Agency Workflow (Vendor-Agnostic)

This repository uses **groundhog-agency** with Groundhog's `agent-git` / `agent-gh` broker. Works identically in **Claude Code**, **Antigravity**, and **Codex**:

- **Skills:** `/spec <idea>` (grill → spec + tickets), `/next [N]` (dispatch up to 3 tickets → `implementer` → fresh-context `reviewer` → ship PR), `/next-all [max]` (drain backlog batch-by-batch), `/full-auto <idea>` (opt-in one-shot: spec → ready tickets → `/next-all` → `/retro`), `/architect` (git-churn deepening survey), `/research` (parallel primary-source tracks), `/retro` (log learnings to `~/.agency-kb`), `/handoff` (update `STATUS.md` ≤40 lines → start fresh).
- **Roles:** canonical contracts live in `.agents/roles/{implementer,reviewer,scout,researcher}.md` (and `.claude/agents/` for Claude Code).
  - **Claude Code:** uses `.claude/agents/*.md`, `.claude/hooks/gtq.py`, and `.claude/settings.json`.
  - **Antigravity:** runs `run_workflow` pipelines (`.agents/workflows/{next_batch,research_batch,architect_audit}.py`) or `invoke_subagent` (`implementer` in `Workspace: "share"` or `.worktrees/t-<N>`, `reviewer` read-only via `precheck.py` fast-path or `.worktrees/review-t-<N>`, `medium`/`inherit` default, `flash` for S tickets & `scout`).
  - **Codex:** runs in `workspace-write` sandbox with isolated git worktrees under `.worktrees/t-<N>`.
- **UI & front-end work (mandatory):** any ticket touching UI, styling, HTML/CSS/JS front-ends, or rendered media automatically applies `.agents/skills/frontend-design/SKILL.md` (Claude: `.claude/skills/frontend-design/SKILL.md`) — read and follow its anti-slop, typography, layout, and desktop + mobile screenshot self-verification rules.
- **Git, GitHub & agency CLIs:** always invoke `agent-git`, `agent-gh`, `agency-kb` (`search`, `add`, `list`), `agency-gtq` (`verdict`, `metrics`, `report`), `agency-ops` (`sync`, `pick`, `claim`, `ship`, `watch`, `digest`, `handoff`), `agency-install`, and `make verify` as bare standalone commands (using `-C <dir>`, `--repo <owner/repo>`, and `--body-file <file>` as needed) — never pipe (`|`), chain (`&&`, `;`, `||`), use `cd ... &&` or `$(...)`, prefix with `VAR=`, or use full binary paths (`/abs/path/.local/bin/...` or `~/.local/bin/...`). Work on `agent/<persona>/t-<N>-<slug>` branches, label PRs `agent-authored`, and respect `groundhog agent-git status` (`autonomous` vs `human-review`). Never push directly to `main`/`master`.
- **Offline verification (`agent-box`):** by default, run tests and verify commands inside Groundhog's offline `agent-box` (`agent-box -- <verify-cmd>`) for zero-network, zero-credential execution (auto-starts OrbStack; falls back to host only for macOS-only tooling).
- **Read hygiene:** Batch independent read-only tool calls in one parallel turn; never re-read an unchanged file already in context.
- **Compact instructions:** when compacting, keep ticket numbers and branches in flight, PR numbers, decisions and reasons, open questions for the maintainer, and the next action. Drop tool output, file contents, diffs, and anything already in an issue or `STATUS.md`.
<!-- groundhog-agency:end -->
