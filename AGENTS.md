<!-- groundhog-agency:start -->
## Groundhog Agency Workflow

This repository uses **groundhog-agency** with `agent-git` / `agent-gh` and offline `agent-box`.

- **Skills:** `/agency-spec <idea>`, `/agency-next [N]` (dispatch up to 3 tickets via `.agents/workflows/next_batch.py` → `.ws/t-<N>` → `precheck.py --ws` → `reviewer` → `agency-ops ship --ws`), `/agency-next-all [max]` (streaming DAG pool, concurrency 4–6), `/agency-full-auto <idea>`, `/agency-architect`, `/agency-research`, `/agency-retro`, `/agency-handoff`, `/agency-humanizer`.
- **Roles & workspaces:** canonical contracts live in `.agents/roles/{implementer,reviewer,scout,researcher}.md`. `implementer` and `reviewer` are **VCS-blind** inside `.ws/t-<N>` CoW workspaces (no mutating git commands).
- **UI & front-end work (mandatory):** any UI, styling, HTML/CSS/JS, or rendered-media ticket automatically applies `.agents/skills/agency-frontend-design/SKILL.md` (anti-slop, typography, layout, desktop + mobile screenshot self-verification).
- **CLIs:** invoke `agent-git`, `agent-gh`, `agency-kb`, `agency-gtq`, `agency-ops` (`ws`, `board`, `sync`, `ship`, `handoff`), `agency-install`, and `make verify` as bare standalone commands (`-C <dir>`, `--repo <owner/repo>`, `--body-file <file>`) — never pipe (`|`), chain (`&&`, `;`, `||`), use `cd ... &&`, `$(...)`, `VAR=`, or full paths. Work on `agent/<persona>/t-<N>-<slug>` branches, label PRs `agent-authored`, respect `groundhog agent-git status`, and never push to `main`/`master`.
- **Offline verify (`agent-box`):** run tests/verify inside `agent-box --dir .ws/t-<N> -- <verify-cmd>` (falls back to host only for macOS-only tooling).
- **Read & context hygiene:** pass `StartLine`/`EndLine` (`<=250` lines) on large files. Batch independent read-only tool calls in one parallel turn; never re-read an unchanged file already in context. At high context (120k warning or ceiling), rewrite `STATUS.md` (≤40 lines) and run bare `agency-ops handoff` (fallback `python3 -I .agents/ops.py handoff`) to spawn a fresh continuation session automatically instead of asking the maintainer to open a new session. When compacting, keep ticket/PR numbers, branches in flight, decisions, open questions, and next action.
<!-- groundhog-agency:end -->
