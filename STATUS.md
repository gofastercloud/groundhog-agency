# Status (2026-12-02 07:56)
## Goal
Spec #104 (`/agency-full-auto`): fleet-sweep harness bugfixes, install parity, and token-efficiency improvements — **all tickets shipped & merged**.
## In flight
- **Shipped & merged:**
  - `pretool-write` root-anchoring fix → PR #111 (`harness/.claude/hooks/agy_hooks.py`, `tests/test_agy_hooks.py`; synced `.agents/agy_hooks.py`).
  - #107 → PR #110 (`install.py` managed-block drift check, `.agents/__pycache__/` exclude, stale `.claude/hooks/agy_hooks.py` cleanup).
  - #105 → PR #112 (`agy_hooks`: `-C` in push guard, skip subagent auto-handoff, close `StartLine` read bypass).
  - #106 → PR #113 (`gtq`: newline-safe `verdicts.csv`, `report --project`, py312 ruff cleanliness).
  - #108 → PR #114 (`repomap` per-file symbol cap + expanded `trim.py` auto-wrapping).
  - #109 → PR #115 (worktree `.agency/` common-dir resolution + `events.jsonl` hook telemetry).
- **Remaining `ready-for-agent`:** 0 (backlog drained).
## Waiting on you
- Optional: run `agency-install` / sync `.agents/` across the fleet to propagate the newly merged harness fixes, and close Spec #104 when satisfied.
- Run the `groundhog` Keychain unlock + rescue zsh script to ship `#54` and `#55`.
## Decisions
- Anchored `handle_pretool_write` to repo-relative `gtq.DIFF_PROTECTED_PATH` (including nested `.worktrees/<name>/` and `.claude/worktrees/<name>/` prefixes) with `gtq.PROTECTED_PATH` fallback for outside-repo paths, and restricted `os.path.realpath` in `_path_candidates` to absolute paths.
## Next
- Run `/agency-retro` to log learnings from Spec #104 or close #104.
