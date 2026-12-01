# Status (2026-12-01 23:32)
## Goal
Completed Token Efficiency Waves 1–4, Invisible Auto-Handoff (Spec #71), and fixed `gtq.py` `diff_problems` `harness/.claude/` protected-path false positive.
## In flight
- None
## Waiting on you
- None
## Decisions
- `gtq.py` `diff_problems` uses root-anchored `DIFF_PROTECTED_PATH` for harness/CI/git directories while keeping nested `AGENTS.md`/`CLAUDE.md` protected, so `harness/.claude/` template source files aren't flagged.
- Excluded `.claude` alongside `.agents` and `.worktrees` in `pyproject.toml` so `make verify` stays clean after `--vendors all` installs.
## Next
- Run `/spec <idea>` for the next wave of work.
