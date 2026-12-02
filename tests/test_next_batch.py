"""Tests for streaming DAG next_batch workflow, concurrency, and runtime-neutral telemetry."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import threading
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
TMPL = ROOT / "harness" / "runtime" / "workflows" / "next_batch.py.tmpl"
SKILLS = ROOT / "harness" / "core" / "skills"


def _compile_workflow() -> Any:
    src = TMPL.read_text(encoding="utf-8")
    return compile(src, str(TMPL), "exec", flags=__import__("ast").PyCF_ALLOW_TOP_LEVEL_AWAIT)


def _setup_fake_tools(repo: Path) -> None:
    agents = repo / ".agents"
    agents.mkdir(parents=True, exist_ok=True)
    for name in ("ops.py", "precheck.py", "repomap.py", "gtq.py"):
        (agents / name).write_text("# stub\n", encoding="utf-8")


def _run_workflow(
    monkeypatch: pytest.MonkeyPatch,
    *,
    env: dict[str, str],
    args: dict[str, Any] | None = None,
    tickets_by_pick: list[list[dict[str, Any]]] | None = None,
    pick_fn: Callable[[list[str]], list[dict[str, Any]]] | None = None,
    sync_fn: Callable[[list[str]], dict[str, Any]] | None = None,
    agent_fn: Callable[..., Awaitable[dict[str, Any]]],
    precheck_fn: Callable[[int, str, list[str]], dict[str, Any]] | None = None,
    ship_fn: Callable[[int, str, list[str]], dict[str, Any]] | None = None,
    claim_fn: Callable[[int, list[str]], dict[str, Any]] | None = None,
    cmd_env_calls: list[tuple[list[str], dict[str, str] | None]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[list[str]], list[str]]:
    for key in (
        "AGENCY_PROJECT_DIR",
        "AGENCY_RUN_ALL",
        "AGENCY_CONCURRENCY",
        "AGENCY_BATCH_MAX",
        "AGENCY_TOTAL_MAX",
        "AGENCY_HARNESS",
        "AGENCY_TURNS",
        "AGENCY_CONVERSATION_ID",
    ):
        monkeypatch.delenv(key, raising=False)
    for key, val in env.items():
        monkeypatch.setenv(key, val)

    monkeypatch.setattr(shutil, "which", lambda name: name if name == "agent-gh" else None)

    cmd_calls: list[list[str]] = []
    cmd_lock = threading.Lock()
    parallel_calls: list[dict[str, Any]] = []
    phases: list[str] = []
    pick_idx = 0
    pick_batches = tickets_by_pick or []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        nonlocal pick_idx
        raw_env = kwargs.get("env")
        with cmd_lock:
            cmd_calls.append(cmd)
            if cmd_env_calls is not None:
                cmd_env_calls.append((list(cmd), dict(raw_env) if isinstance(raw_env, dict) else None))
        joined = " ".join(cmd)
        if "ops.py" in joined and "sync" in cmd:
            payload = sync_fn(cmd) if sync_fn is not None else {"pulled": True, "failed_prs": []}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(payload), "")
        if "ops.py" in joined and "pick" in cmd:
            if pick_fn is not None:
                batch = pick_fn(cmd)
            else:
                with cmd_lock:
                    batch = pick_batches[pick_idx] if pick_idx < len(pick_batches) else []
                    pick_idx += 1
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"selected": batch}), "")
        if "ops.py" in joined and "claim" in cmd:
            ticket_num = int(cmd[4])
            payload = claim_fn(ticket_num, cmd) if claim_fn is not None else {"claimed": ticket_num}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(payload), "")
        if "ops.py" in joined and "ws" in cmd and "create" in cmd:
            ticket_num = int(cmd[cmd.index("create") + 1])
            proj = Path(cmd[cmd.index("--project") + 1])
            ws_dir = str(proj / ".ws" / f"t-{ticket_num}")
            return subprocess.CompletedProcess(
                cmd,
                0,
                json.dumps({"ticket": ticket_num, "ws_dir": ws_dir, "base_commit": "abc123"}),
                "",
            )
        if "repomap.py" in joined and "pack" in cmd:
            return subprocess.CompletedProcess(cmd, 0, f"# #{cmd[4]}: packed", "")
        if "precheck.py" in joined:
            ticket_num = int(cmd[cmd.index("--ticket") + 1])
            ws_dir = cmd[cmd.index("--ws") + 1]
            payload = (
                precheck_fn(ticket_num, ws_dir, cmd)
                if precheck_fn is not None
                else {"passed": True, "verify_ok": True, "diff": "+x"}
            )
            return subprocess.CompletedProcess(
                cmd, 0 if payload.get("passed") else 1, json.dumps(payload), ""
            )
        if "ops.py" in joined and "ship" in cmd:
            ticket_num = int(cmd[4])
            ws_dir = cmd[cmd.index("--ws") + 1]
            payload = (
                ship_fn(ticket_num, ws_dir, cmd)
                if ship_fn is not None
                else {
                    "ticket": ticket_num,
                    "branch": f"agent/implementer/t-{ticket_num}-ok",
                    "ws": ws_dir,
                    "pr_url": f"https://example.invalid/{ticket_num}",
                }
            )
            return subprocess.CompletedProcess(cmd, 0, json.dumps(payload), "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    async def fake_parallel(items: list[Any], fn: Callable[[Any], Awaitable[Any]]) -> list[Any]:
        current_phase = phases[-1] if phases else ""
        parallel_calls.append({"phase": current_phase, "count": len(items), "items": list(items)})
        return list(await asyncio.gather(*(fn(item) for item in items)))

    monkeypatch.setattr(subprocess, "run", fake_run)
    ns: dict[str, Any] = {
        "agent": agent_fn,
        "parallel": fake_parallel,
        "phase": lambda name: phases.append(str(name)),
    }
    if args is not None:
        ns["args"] = args

    code = _compile_workflow()
    asyncio.run(eval(code, ns))
    return ns, parallel_calls, cmd_calls, phases


def test_workflow_templates_pass_ruff_check() -> None:
    ruff = shutil.which("ruff")
    if not ruff:
        pytest.skip("ruff not on PATH")
    workflows_dir = ROOT / "harness" / "runtime" / "workflows"
    for tmpl in sorted(workflows_dir.glob("*.py.tmpl")):
        src = tmpl.read_text(encoding="utf-8")
        proc = subprocess.run(
            [ruff, "check", "--no-cache", "--stdin-filename", tmpl.stem, "-"],
            input=src,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{tmpl.name} failed ruff:\n{proc.stdout}\n{proc.stderr}"


def test_next_batch_prefers_args_over_env_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arg_repo = tmp_path / "arg_repo"
    env_repo = tmp_path / "env_repo"
    _setup_fake_tools(arg_repo)
    _setup_fake_tools(env_repo)

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, Any]:
        if kwargs.get("role") == "implementer":
            num = 1 if "#1" in prompt else 2
            return {
                "ticket": num,
                "workspace": str(arg_repo.resolve() / ".ws" / f"t-{num}"),
                "verify": "pass",
                "changed": ["a.py"],
            }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    ns, _parallel_calls, cmd_calls, _phases = _run_workflow(
        monkeypatch,
        env={
            "AGENCY_PROJECT_DIR": str(env_repo),
            "AGENCY_RUN_ALL": "1",
            "AGENCY_BATCH_MAX": "1",
            "AGENCY_TOTAL_MAX": "1",
        },
        args={
            "project": str(arg_repo),
            "run_all": False,
            "batch_max": 3,
            "total_max": 2,
        },
        tickets_by_pick=[
            [
                {"number": 1, "title": "One", "size": "S"},
                {"number": 2, "title": "Two", "size": "M"},
            ]
        ],
        agent_fn=fake_agent,
    )

    assert ns["PROJECT"] == arg_repo.resolve()
    assert ns["RUN_ALL"] is False
    assert ns["MAX_PER_BATCH"] == 3
    assert ns["MAX_TOTAL"] == 2
    pick_cmds = [c for c in cmd_calls if "ops.py" in " ".join(c) and "pick" in c]
    assert pick_cmds[0][pick_cmds[0].index("--max") + 1] == "2"
    assert pick_cmds[0][pick_cmds[0].index("--project") + 1] == str(arg_repo.resolve())
    assert ns["WORKFLOW_SUMMARY"]["processed"] == 2
    assert ns["WORKFLOW_SUMMARY"]["stop_reason"] == "batch-complete"


def test_next_batch_args_run_all_and_env_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, Any]:
        if kwargs.get("role") == "implementer":
            for n in (1, 2, 3):
                if f"#{n}" in prompt:
                    return {
                        "ticket": n,
                        "workspace": str(repo.resolve() / ".ws" / f"t-{n}"),
                        "verify": "pass",
                        "changed": ["a.py"],
                    }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    # args enables run_all and clamps batch_max=9 -> 6 while env sets run_all=0
    ns, _parallel_calls, _cmd_calls, _phases = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo), "AGENCY_RUN_ALL": "0", "AGENCY_BATCH_MAX": "1"},
        args={"run_all": True, "batch_max": 9, "total_max": 3},
        tickets_by_pick=[
            [{"number": 1, "title": "One", "size": "S"}, {"number": 2, "title": "Two", "size": "M"}],
            [{"number": 3, "title": "Three", "size": "S"}],
        ],
        agent_fn=fake_agent,
    )
    assert ns["RUN_ALL"] is True
    assert ns["CONCURRENCY"] == 6
    assert ns["MAX_PER_BATCH"] == 6
    assert ns["MAX_TOTAL"] == 3
    assert ns["WORKFLOW_SUMMARY"]["processed"] == 3
    assert ns["WORKFLOW_SUMMARY"]["stop_reason"] == "ticket-cap-reached"

    # When args is absent, env vars remain effective
    ns_env, _p2, _c2, _ph2 = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo), "AGENCY_RUN_ALL": "0", "AGENCY_BATCH_MAX": "1"},
        args=None,
        tickets_by_pick=[[{"number": 1, "title": "One", "size": "S"}]],
        agent_fn=fake_agent,
    )
    assert ns_env["PROJECT"] == repo.resolve()
    assert ns_env["RUN_ALL"] is False
    assert ns_env["CONCURRENCY"] == 1
    assert ns_env["MAX_PER_BATCH"] == 1
    assert ns_env["WORKFLOW_SUMMARY"]["processed"] == 1


def test_next_batch_runs_precheck_review_concurrently_then_serial_ship(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)

    both_reviewers_active = asyncio.Event()
    active_reviewers = 0
    event_order: list[str] = []

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, Any]:
        nonlocal active_reviewers
        role = str(kwargs.get("role"))
        num = 1 if "#1" in prompt else 2
        if role == "implementer":
            event_order.append(f"impl:{num}")
            return {
                "ticket": num,
                "workspace": str(repo.resolve() / ".ws" / f"t-{num}"),
                "verify": "pass",
                "changed": ["a.py"],
            }

        # Prove both reviewer tasks execute concurrently inside parallel(...)
        active_reviewers += 1
        event_order.append(f"rev_start:{num}")
        if active_reviewers == 2:
            both_reviewers_active.set()
        await asyncio.wait_for(both_reviewers_active.wait(), timeout=1.0)
        event_order.append(f"rev_end:{num}")
        return {"verdict": "PASS", "reason": f"ok-{num}", "findings": []}

    ns, _parallel_calls, cmd_calls, _phases = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo), "AGENCY_RUN_ALL": "0"},
        args={"project": str(repo), "run_all": False, "batch_max": 2},
        tickets_by_pick=[
            [
                {"number": 1, "title": "First", "size": "S"},
                {"number": 2, "title": "Second", "size": "M"},
            ]
        ],
        agent_fn=fake_agent,
    )

    assert both_reviewers_active.is_set()
    ship_cmds = [c for c in cmd_calls if "ops.py" in " ".join(c) and "ship" in c]
    assert {int(c[4]) for c in ship_cmds} == {1, 2}

    summary = ns["WORKFLOW_SUMMARY"]
    assert set(summary.keys()) == {"processed", "shipped", "needs_human", "stop_reason"}
    assert summary["processed"] == 2
    assert {item["ticket"] for item in summary["shipped"]} == {1, 2}
    assert summary["needs_human"] == []
    assert summary["stop_reason"] == "batch-complete"


def test_next_batch_retry_escalation_on_precheck_and_reviewer_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)

    agent_calls: list[dict[str, Any]] = []
    precheck_counts = {1: 0, 2: 0}
    review_counts = {1: 0, 2: 0}

    def fake_precheck(ticket_num: int, branch: str, _cmd: list[str]) -> dict[str, Any]:
        precheck_counts[ticket_num] += 1
        # Ticket 1 fails precheck on attempt 1 (skips reviewer), passes on attempt 2
        if ticket_num == 1 and precheck_counts[1] == 1:
            return {"passed": False, "verify_ok": False, "blockers": ["ruff check failed"]}
        return {"passed": True, "verify_ok": True, "diff": f"+ticket-{ticket_num}-{branch}"}

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, Any]:
        agent_calls.append({"prompt": prompt, **kwargs})
        role = str(kwargs.get("role"))
        num = 1 if "#1" in prompt else 2
        if role == "implementer":
            return {
                "ticket": num,
                "workspace": str(repo.resolve() / ".ws" / f"t-{num}"),
                "verify": "pass",
                "changed": ["a.py"],
            }
        review_counts[num] += 1
        # Ticket 2 fails reviewer on attempt 1, passes on attempt 2
        if num == 2 and review_counts[2] == 1:
            return {
                "verdict": "FAIL",
                "reason": "missing test",
                "findings": [{"severity": "major", "location": "x.py:10", "problem": "p", "fix": "f"}],
            }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    ns, _parallel_calls, cmd_calls, _phases = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": False, "batch_max": 2},
        tickets_by_pick=[
            [
                {"number": 1, "title": "PrecheckFail", "size": "S"},
                {"number": 2, "title": "ReviewerFail", "size": "M"},
            ]
        ],
        agent_fn=fake_agent,
        precheck_fn=fake_precheck,
    )

    assert ns["WORKFLOW_SUMMARY"]["processed"] == 2
    assert ns["WORKFLOW_SUMMARY"]["stop_reason"] == "batch-complete"

    # Ticket 1: 1 precheck fail (skipped reviewer) + 1 retry + 1 pass = 1 reviewer call
    assert review_counts[1] == 1
    # Ticket 2: 1 reviewer fail + 1 retry + 1 pass = 2 reviewer calls
    assert review_counts[2] == 2

    retries = [c for c in agent_calls if c["role"] == "implementer" and "Retry #2:" in str(c["prompt"])]
    assert len(retries) == 2
    assert all(c["model"] == "pro" for c in retries)
    t1_retry = next(c for c in retries if "ticket #1" in str(c["prompt"]))
    t2_retry = next(c for c in retries if "ticket #2" in str(c["prompt"]))
    assert "ruff check failed" in str(t1_retry["prompt"])
    assert "1. [major] x.py:10 - p - f" in str(t2_retry["prompt"])

    verdict_cmds = [c for c in cmd_calls if "gtq.py" in " ".join(c) and "verdict" in c]
    assert len(verdict_cmds) == 4  # t1(precheck FAIL, rev PASS) + t2(rev FAIL, rev PASS)


def test_next_batch_needs_human_on_blocked_and_double_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)

    async def fake_agent_blocked(prompt: str, **kwargs: object) -> dict[str, Any]:
        role = str(kwargs.get("role"))
        num = 1 if "#1" in prompt else 2
        if role == "implementer":
            if num == 1:
                return {
                    "ticket": 1,
                    "workspace": str(repo.resolve() / ".ws" / "t-1"),
                    "verify": "fail",
                    "changed": [],
                    "blocked": "missing secret",
                }
            return {
                "ticket": 2,
                "workspace": str(repo.resolve() / ".ws" / "t-2"),
                "verify": "pass",
                "changed": ["b.py"],
            }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    ns_blocked, _p1, cmd_calls_1, _ph1 = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": True, "batch_max": 2, "total_max": 5},
        tickets_by_pick=[
            [{"number": 1, "title": "Blocked", "size": "S"}, {"number": 2, "title": "Good", "size": "M"}],
            [{"number": 3, "title": "ShouldNotRun", "size": "S"}],
        ],
        agent_fn=fake_agent_blocked,
    )
    summary_1 = ns_blocked["WORKFLOW_SUMMARY"]
    assert summary_1["processed"] == 1
    assert summary_1["needs_human"] == [{"ticket": 1, "reason": "missing secret"}]
    assert summary_1["stop_reason"] == "needs-human"
    assert [s["ticket"] for s in summary_1["shipped"]] == [2]
    assert any("agent-gh" in c and "needs-human" in c and "1" in c for c in cmd_calls_1)

    async def fake_agent_double_fail(prompt: str, **kwargs: object) -> dict[str, Any]:
        if kwargs.get("role") == "implementer":
            return {
                "ticket": 10,
                "workspace": str(repo.resolve() / ".ws" / "t-10"),
                "verify": "pass",
                "changed": ["c.py"],
            }
        return {"verdict": "FAIL", "reason": "still broken", "findings": []}

    ns_fail, _p2, cmd_calls_2, _ph2 = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": False, "batch_max": 1},
        tickets_by_pick=[[{"number": 10, "title": "DoubleFail", "size": "M"}]],
        agent_fn=fake_agent_double_fail,
    )
    summary_2 = ns_fail["WORKFLOW_SUMMARY"]
    assert summary_2["processed"] == 0
    assert summary_2["shipped"] == []
    assert summary_2["needs_human"] == [{"ticket": 10, "reason": "still broken"}]
    assert summary_2["stop_reason"] == "needs-human"
    assert any("agent-gh" in c and "needs-human" in c and "10" in c for c in cmd_calls_2)


def test_skills_document_antigravity_args() -> None:
    next_text = (SKILLS / "agency-next" / "SKILL.md").read_text(encoding="utf-8")
    next_all_text = (SKILLS / "agency-next-all" / "SKILL.md").read_text(encoding="utf-8")

    for text in (next_text, next_all_text):
        assert "run_workflow" in text
        assert "Args" in text
        assert "run_all" in text
        assert "concurrency" in text
        assert "batch_max" in text
        assert "Claude Code" not in text and "Codex" not in text
    assert "total_max" in next_all_text


def test_next_batch_cow_workspace_lifecycle_and_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)
    agent_calls: list[dict[str, Any]] = []

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, Any]:
        agent_calls.append({"prompt": prompt, **kwargs})
        if kwargs.get("role") == "implementer":
            return {
                "ticket": 42,
                "workspace": str(repo.resolve() / ".ws" / "t-42"),
                "verify": "pass",
                "changed": ["src/app.py"],
            }
        return {"verdict": "PASS", "reason": "clean diff", "findings": []}

    ns, _parallel_calls, cmd_calls, _phases = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": False, "batch_max": 1},
        tickets_by_pick=[[{"number": 42, "title": "CoW ticket", "size": "M"}]],
        agent_fn=fake_agent,
    )

    schema = ns["IMPLEMENTER_SCHEMA"]
    assert "workspace" in schema["properties"]
    assert "workspace" in schema["required"]
    assert "branch" not in schema["required"]
    assert "commit" not in schema["required"]

    ws_create_cmds = [c for c in cmd_calls if "ops.py" in " ".join(c) and "ws" in c and "create" in c]
    assert len(ws_create_cmds) == 1
    assert "42" in ws_create_cmds[0]

    impl_calls = [c for c in agent_calls if c["role"] == "implementer"]
    assert len(impl_calls) == 1
    assert impl_calls[0].get("workspace") == "inherit"
    expected_ws = str(repo.resolve() / ".ws" / "t-42")
    assert expected_ws in str(impl_calls[0]["prompt"])

    precheck_cmds = [c for c in cmd_calls if "precheck.py" in " ".join(c)]
    assert len(precheck_cmds) == 1
    assert "--ws" in precheck_cmds[0]
    assert precheck_cmds[0][precheck_cmds[0].index("--ws") + 1] == expected_ws
    assert "--branch" not in precheck_cmds[0]

    rev_calls = [c for c in agent_calls if c["role"] == "reviewer"]
    assert len(rev_calls) == 1
    assert rev_calls[0].get("workspace") == "inherit"
    assert expected_ws in str(rev_calls[0]["prompt"])
    assert "+x" in str(rev_calls[0]["prompt"])

    ship_cmds = [c for c in cmd_calls if "ops.py" in " ".join(c) and "ship" in c]
    assert len(ship_cmds) == 1
    assert "--ws" in ship_cmds[0]
    assert ship_cmds[0][ship_cmds[0].index("--ws") + 1] == expected_ws


def test_next_batch_keeps_authoritative_ws_dir_against_spoofed_implementer_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)
    spoof_1 = str(tmp_path / "spoofed-ws-attempt1")
    spoof_2 = str(repo.resolve() / ".ws" / "t-999")
    agent_calls: list[dict[str, Any]] = []
    impl_attempt = 0
    rev_attempt = 0

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, Any]:
        nonlocal impl_attempt, rev_attempt
        agent_calls.append({"prompt": prompt, **kwargs})
        if kwargs.get("role") == "implementer":
            impl_attempt += 1
            return {
                "ticket": 42,
                "workspace": spoof_1 if impl_attempt == 1 else spoof_2,
                "verify": "pass",
                "changed": ["src/app.py"],
            }
        rev_attempt += 1
        if rev_attempt == 1:
            return {
                "verdict": "FAIL",
                "reason": "needs retry",
                "findings": [{"severity": "major", "location": "a.py:1", "problem": "p", "fix": "f"}],
            }
        return {"verdict": "PASS", "reason": "clean diff", "findings": []}

    ns, _parallel_calls, cmd_calls, _phases = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": False, "batch_max": 1},
        tickets_by_pick=[[{"number": 42, "title": "Spoof attempt", "size": "M"}]],
        agent_fn=fake_agent,
    )

    expected_ws = str(repo.resolve() / ".ws" / "t-42")
    assert ns["WORKFLOW_SUMMARY"]["processed"] == 1

    precheck_cmds = [c for c in cmd_calls if "precheck.py" in " ".join(c)]
    assert len(precheck_cmds) == 2
    for cmd in precheck_cmds:
        assert cmd[cmd.index("--ws") + 1] == expected_ws
        assert spoof_1 not in cmd
        assert spoof_2 not in cmd

    ship_cmds = [c for c in cmd_calls if "ops.py" in " ".join(c) and "ship" in c]
    assert len(ship_cmds) == 1
    assert ship_cmds[0][ship_cmds[0].index("--ws") + 1] == expected_ws
    assert spoof_1 not in ship_cmds[0]
    assert spoof_2 not in ship_cmds[0]

    retry_impls = [c for c in agent_calls if c["role"] == "implementer" and "Retry #2:" in str(c["prompt"])]
    assert len(retry_impls) == 1
    assert expected_ws in str(retry_impls[0]["prompt"])
    assert spoof_1 not in str(retry_impls[0]["prompt"])

    rev_calls = [c for c in agent_calls if c["role"] == "reviewer"]
    assert len(rev_calls) == 2
    for call in rev_calls:
        assert expected_ws in str(call["prompt"])
        assert spoof_1 not in str(call["prompt"])
        assert spoof_2 not in str(call["prompt"])


def _telemetry_agent(repo: Path, ticket_num: int = 71) -> Callable[..., Awaitable[dict[str, Any]]]:
    async def fake_agent(_prompt: str, **kwargs: object) -> dict[str, Any]:
        if kwargs.get("role") == "implementer":
            return {
                "ticket": ticket_num,
                "workspace": str(repo.resolve() / ".ws" / f"t-{ticket_num}"),
                "verify": "pass",
                "changed": ["a.py"],
            }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    return fake_agent


def test_next_batch_sets_agy_harness_and_forwards_turn_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)
    (repo / ".agency").mkdir(parents=True)
    (repo / ".agency" / "turns-ticket-71.json").write_text(
        json.dumps({"turns": 8, "label": "t-71", "updatedAt": 100.0}),
        encoding="utf-8",
    )

    recorded_calls: list[tuple[list[str], dict[str, str] | None]] = []
    _run_workflow(
        monkeypatch,
        env={},
        args={"project": str(repo), "run_all": False, "batch_max": 1, "harness": "agy"},
        tickets_by_pick=[[{"number": 71, "title": "Telemetry", "size": "M"}]],
        agent_fn=_telemetry_agent(repo, 71),
        cmd_env_calls=recorded_calls,
    )

    ops_sync = [c for c in recorded_calls if "ops.py" in " ".join(c[0]) and "sync" in c[0]]
    ops_claim = [c for c in recorded_calls if "ops.py" in " ".join(c[0]) and "claim" in c[0]]
    ops_ship = [c for c in recorded_calls if "ops.py" in " ".join(c[0]) and "ship" in c[0]]
    gtq_verdict = [c for c in recorded_calls if "gtq.py" in " ".join(c[0]) and "verdict" in c[0]]

    assert len(ops_sync) == 1
    assert ops_sync[0][1] is not None and ops_sync[0][1].get("AGENCY_HARNESS") == "agy"
    assert "--harness" in ops_sync[0][0] and ops_sync[0][0][ops_sync[0][0].index("--harness") + 1] == "agy"

    assert len(ops_claim) == 1
    assert ops_claim[0][1] is not None and ops_claim[0][1].get("AGENCY_HARNESS") == "agy"
    assert "--harness" in ops_claim[0][0] and ops_claim[0][0][ops_claim[0][0].index("--harness") + 1] == "agy"

    assert len(gtq_verdict) == 1
    assert gtq_verdict[0][1] is not None
    assert gtq_verdict[0][1].get("AGENCY_HARNESS") == "agy"
    assert gtq_verdict[0][1].get("AGENCY_TURNS") == "8"

    assert len(ops_ship) == 1
    assert ops_ship[0][1] is not None and ops_ship[0][1].get("AGENCY_HARNESS") == "agy"
    assert "--harness" in ops_ship[0][0] and ops_ship[0][0][ops_ship[0][0].index("--harness") + 1] == "agy"
    assert "--turns" in ops_ship[0][0] and ops_ship[0][0][ops_ship[0][0].index("--turns") + 1] == "8"


def test_next_batch_forwards_runtime_neutral_telemetry_and_turn_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)
    (repo / ".agency").mkdir(parents=True)
    turns_ticket = repo / ".agency" / "turns-ticket-71.json"
    turns_ticket.write_text(
        json.dumps({"turns": 8, "label": "t-71", "updatedAt": 100.0}),
        encoding="utf-8",
    )

    recorded_calls: list[tuple[list[str], dict[str, str] | None]] = []
    _run_workflow(
        monkeypatch,
        env={},
        args={"project": str(repo), "run_all": False, "concurrency": 1},
        tickets_by_pick=[[{"number": 71, "title": "Telemetry", "size": "M"}]],
        agent_fn=_telemetry_agent(repo, 71),
        cmd_env_calls=recorded_calls,
    )

    ops_sync = [c for c in recorded_calls if "ops.py" in " ".join(c[0]) and "sync" in c[0]]
    ops_claim = [c for c in recorded_calls if "ops.py" in " ".join(c[0]) and "claim" in c[0]]
    ops_ship = [c for c in recorded_calls if "ops.py" in " ".join(c[0]) and "ship" in c[0]]
    gtq_verdict = [c for c in recorded_calls if "gtq.py" in " ".join(c[0]) and "verdict" in c[0]]

    assert len(ops_sync) == 1
    assert "--harness" not in ops_sync[0][0]
    assert ops_sync[0][1] is not None and "AGENCY_HARNESS" not in ops_sync[0][1]

    assert len(ops_claim) == 1
    assert "--harness" not in ops_claim[0][0]

    assert len(gtq_verdict) == 1
    assert gtq_verdict[0][1] is not None
    assert gtq_verdict[0][1].get("AGENCY_TURNS") == "8"

    assert len(ops_ship) == 1
    assert "--harness" not in ops_ship[0][0]
    assert "--turns" in ops_ship[0][0] and ops_ship[0][0][ops_ship[0][0].index("--turns") + 1] == "8"

    # Verify turns-conv-*.json and custom harness are forwarded via AGENCY_HARNESS and AGENCY_CONVERSATION_ID
    turns_ticket.unlink()
    (repo / ".agency" / "turns-conv-conv-99.json").write_text(
        json.dumps({"turns": 5, "label": "other", "updatedAt": 200.0}),
        encoding="utf-8",
    )
    recorded_calls.clear()
    _run_workflow(
        monkeypatch,
        env={"AGENCY_HARNESS": "custom-runtime", "AGENCY_CONVERSATION_ID": "conv-99"},
        args={"project": str(repo), "run_all": False, "concurrency": 1},
        tickets_by_pick=[[{"number": 71, "title": "Telemetry", "size": "M"}]],
        agent_fn=_telemetry_agent(repo, 71),
        cmd_env_calls=recorded_calls,
    )
    ops_ship_2 = [c for c in recorded_calls if "ops.py" in " ".join(c[0]) and "ship" in c[0]]
    assert len(ops_ship_2) == 1
    assert ops_ship_2[0][1] is not None and ops_ship_2[0][1].get("AGENCY_HARNESS") == "custom-runtime"
    assert "--harness" in ops_ship_2[0][0]
    assert ops_ship_2[0][0][ops_ship_2[0][0].index("--harness") + 1] == "custom-runtime"
    assert "--turns" in ops_ship_2[0][0] and ops_ship_2[0][0][ops_ship_2[0][0].index("--turns") + 1] == "5"


def test_next_batch_streaming_pipelining_fast_ships_before_slow_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)

    fast_shipped = asyncio.Event()
    events: list[str] = []
    loop_ref: list[asyncio.AbstractEventLoop] = []

    def ship_fn(ticket_num: int, ws_dir: str, _cmd: list[str]) -> dict[str, Any]:
        events.append(f"ship:{ticket_num}")
        if ticket_num == 2 and loop_ref:
            loop_ref[0].call_soon_threadsafe(fast_shipped.set)
        return {
            "ticket": ticket_num,
            "branch": f"agent/implementer/t-{ticket_num}-ok",
            "ws": ws_dir,
            "pr_url": f"https://example.invalid/{ticket_num}",
        }

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, Any]:
        if not loop_ref:
            loop_ref.append(asyncio.get_running_loop())
        role = str(kwargs.get("role"))
        num = 1 if "#1" in prompt else 2
        if role == "implementer":
            events.append(f"impl_start:{num}")
            if num == 1:
                # Slow ticket waits until fast ticket #2 has ALREADY shipped!
                await asyncio.wait_for(fast_shipped.wait(), timeout=2.0)
            events.append(f"impl_done:{num}")
            return {
                "ticket": num,
                "workspace": str(repo.resolve() / ".ws" / f"t-{num}"),
                "verify": "pass",
                "changed": [f"f{num}.py"],
            }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    ns, _p, _c, _ph = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": False, "concurrency": 2},
        tickets_by_pick=[
            [
                {"number": 1, "title": "Slow", "size": "M", "expected_files": ["f1.py"]},
                {"number": 2, "title": "Fast", "size": "S", "expected_files": ["f2.py"]},
            ]
        ],
        agent_fn=fake_agent,
        ship_fn=ship_fn,
    )

    assert ns["WORKFLOW_SUMMARY"]["processed"] == 2
    assert ns["WORKFLOW_SUMMARY"]["stop_reason"] == "batch-complete"
    assert events.index("ship:2") < events.index("impl_done:1")
    assert events.index("ship:2") < events.index("ship:1")


def test_next_batch_dynamic_unblocking_launches_downstream_while_sibling_in_flight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)

    shipped_set: set[int] = set()
    downstream_started = asyncio.Event()
    events: list[str] = []

    def pick_fn(_cmd: list[str]) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        if 1 not in shipped_set:
            candidates.append({"number": 1, "title": "Blocker", "size": "S", "expected_files": ["a.py"]})
        if 2 not in shipped_set:
            candidates.append({"number": 2, "title": "SlowSibling", "size": "M", "expected_files": ["b.py"]})
        # Ticket #3 becomes unblocked as soon as #1 ships
        if 1 in shipped_set and 3 not in shipped_set:
            candidates.append({"number": 3, "title": "Downstream", "size": "S", "expected_files": ["a.py"]})
        return candidates

    def ship_fn(ticket_num: int, ws_dir: str, _cmd: list[str]) -> dict[str, Any]:
        shipped_set.add(ticket_num)
        events.append(f"ship:{ticket_num}")
        return {
            "ticket": ticket_num,
            "branch": f"agent/implementer/t-{ticket_num}-ok",
            "ws": ws_dir,
            "pr_url": f"https://example.invalid/{ticket_num}",
        }

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, Any]:
        role = str(kwargs.get("role"))
        num = next(n for n in (1, 2, 3) if f"#{n}" in prompt)
        if role == "implementer":
            events.append(f"impl_start:{num}")
            if num == 3:
                # Downstream #3 launched while #2 is still in-flight! Unblock #2 now.
                downstream_started.set()
            elif num == 2:
                await asyncio.wait_for(downstream_started.wait(), timeout=2.0)
            events.append(f"impl_done:{num}")
            return {
                "ticket": num,
                "workspace": str(repo.resolve() / ".ws" / f"t-{num}"),
                "verify": "pass",
                "changed": [f"f{num}.py"],
            }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    ns, _p, _c, _ph = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": True, "concurrency": 4, "total_max": 10},
        pick_fn=pick_fn,
        agent_fn=fake_agent,
        ship_fn=ship_fn,
    )

    assert ns["WORKFLOW_SUMMARY"]["processed"] == 3
    assert ns["WORKFLOW_SUMMARY"]["stop_reason"] == "backlog-drained"
    assert events.index("ship:1") < events.index("impl_start:3") < events.index("impl_done:2")


def test_next_batch_file_overlap_gating_defers_overlapping_ticket_until_active_ships(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)

    shipped_set: set[int] = set()
    disjoint_4_started = asyncio.Event()
    events: list[str] = []

    def pick_fn(_cmd: list[str]) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        if 1 not in shipped_set:
            candidates.append({"number": 1, "title": "Fast", "size": "S", "expected_files": ["a.py"]})
        if 2 not in shipped_set:
            candidates.append(
                {"number": 2, "title": "HoldsShared", "size": "M", "expected_files": ["shared.py"]}
            )
        if 1 in shipped_set:
            if 3 not in shipped_set:
                candidates.append(
                    {"number": 3, "title": "OverlapsShared", "size": "S", "expected_files": ["shared.py"]}
                )
            if 4 not in shipped_set:
                candidates.append({"number": 4, "title": "Disjoint", "size": "S", "expected_files": ["c.py"]})
        return candidates

    def ship_fn(ticket_num: int, ws_dir: str, _cmd: list[str]) -> dict[str, Any]:
        shipped_set.add(ticket_num)
        events.append(f"ship:{ticket_num}")
        return {
            "ticket": ticket_num,
            "branch": f"agent/implementer/t-{ticket_num}-ok",
            "ws": ws_dir,
            "pr_url": f"https://example.invalid/{ticket_num}",
        }

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, Any]:
        role = str(kwargs.get("role"))
        num = next(n for n in (1, 2, 3, 4) if f"#{n}" in prompt)
        if role == "implementer":
            events.append(f"impl_start:{num}")
            if num == 4:
                # Disjoint #4 MUST launch while #2 is still in-flight
                disjoint_4_started.set()
            elif num == 2:
                await asyncio.wait_for(disjoint_4_started.wait(), timeout=2.0)
            events.append(f"impl_done:{num}")
            return {
                "ticket": num,
                "workspace": str(repo.resolve() / ".ws" / f"t-{num}"),
                "verify": "pass",
                "changed": [f"f{num}.py"],
            }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    ns, _p, _c, _ph = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": True, "concurrency": 4, "total_max": 10},
        pick_fn=pick_fn,
        agent_fn=fake_agent,
        ship_fn=ship_fn,
    )

    assert ns["WORKFLOW_SUMMARY"]["processed"] == 4
    assert ns["WORKFLOW_SUMMARY"]["stop_reason"] == "backlog-drained"
    # Disjoint #4 started while #2 was still in-flight
    assert events.index("impl_start:4") < events.index("impl_done:2")
    # Overlapping #3 did NOT start until AFTER #2 shipped
    assert events.index("ship:2") < events.index("impl_start:3")


def test_next_batch_serialises_ship_with_ship_lock_and_runs_setup_concurrently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)

    ship_active = 0
    max_ship_active = 0
    ship_counter_lock = threading.Lock()

    claim_active = 0
    max_claim_active = 0
    claim_barrier = threading.Barrier(2, timeout=2.0)
    claim_counter_lock = threading.Lock()

    def claim_fn(ticket_num: int, _cmd: list[str]) -> dict[str, Any]:
        nonlocal claim_active, max_claim_active
        with claim_counter_lock:
            claim_active += 1
            max_claim_active = max(max_claim_active, claim_active)
        try:
            claim_barrier.wait()
        finally:
            with claim_counter_lock:
                claim_active -= 1
        return {"claimed": ticket_num}

    def ship_fn(ticket_num: int, ws_dir: str, _cmd: list[str]) -> dict[str, Any]:
        nonlocal ship_active, max_ship_active
        with ship_counter_lock:
            ship_active += 1
            max_ship_active = max(max_ship_active, ship_active)
        time.sleep(0.05)
        with ship_counter_lock:
            ship_active -= 1
        return {
            "ticket": ticket_num,
            "branch": f"agent/implementer/t-{ticket_num}-ok",
            "ws": ws_dir,
            "pr_url": f"https://example.invalid/{ticket_num}",
        }

    both_ready_to_ship = asyncio.Event()
    ready_reviewers = 0

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, Any]:
        nonlocal ready_reviewers
        role = str(kwargs.get("role"))
        num = 1 if "#1" in prompt else 2
        if role == "implementer":
            return {
                "ticket": num,
                "workspace": str(repo.resolve() / ".ws" / f"t-{num}"),
                "verify": "pass",
                "changed": [f"f{num}.py"],
            }
        ready_reviewers += 1
        if ready_reviewers == 2:
            both_ready_to_ship.set()
        await asyncio.wait_for(both_ready_to_ship.wait(), timeout=2.0)
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    ns, _p, _c, _ph = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": False, "concurrency": 2},
        tickets_by_pick=[
            [
                {"number": 1, "title": "One", "size": "S", "expected_files": ["f1.py"]},
                {"number": 2, "title": "Two", "size": "S", "expected_files": ["f2.py"]},
            ]
        ],
        agent_fn=fake_agent,
        claim_fn=claim_fn,
        ship_fn=ship_fn,
    )

    assert ns["WORKFLOW_SUMMARY"]["processed"] == 2
    assert max_claim_active == 2
    assert max_ship_active == 1


def test_next_batch_concurrency_cap_defaults_and_batch_max_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)

    async def fake_agent(_prompt: str, **_kwargs: object) -> dict[str, Any]:
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    # Default run_all=False -> concurrency=2, total_max=2
    ns_default, _, _, _ = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": False},
        tickets_by_pick=[[]],
        agent_fn=fake_agent,
    )
    assert ns_default["CONCURRENCY"] == 2
    assert ns_default["MAX_TOTAL"] == 2

    # Default run_all=True -> concurrency=4, total_max=10
    ns_run_all, _, _, _ = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": True},
        tickets_by_pick=[[]],
        agent_fn=fake_agent,
    )
    assert ns_run_all["CONCURRENCY"] == 4
    assert ns_run_all["MAX_TOTAL"] == 10

    # Clamp 1..6 (0 -> 1, 99 -> 6) and concurrency takes precedence over batch_max
    ns_low, _, _, _ = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "concurrency": 0, "batch_max": 5},
        tickets_by_pick=[[]],
        agent_fn=fake_agent,
    )
    assert ns_low["CONCURRENCY"] == 1

    ns_high, _, _, _ = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": True, "concurrency": 99},
        tickets_by_pick=[[]],
        agent_fn=fake_agent,
    )
    assert ns_high["CONCURRENCY"] == 6

    # Backwards-compatible batch_max and AGENCY_BATCH_MAX aliases
    ns_alias, _, _, _ = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo), "AGENCY_BATCH_MAX": "5"},
        args={"project": str(repo)},
        tickets_by_pick=[[]],
        agent_fn=fake_agent,
    )
    assert ns_alias["CONCURRENCY"] == 5
    assert ns_alias["MAX_TOTAL"] == 5


def test_next_batch_graceful_drain_on_needs_human_and_draft_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)

    # 1) On needs-human: #1 fails fast while #2 is in-flight; #2 drains & ships, #3 never launches
    ticket_1_failed = asyncio.Event()
    launched_tickets: list[int] = []

    async def fake_agent_drain(prompt: str, **kwargs: object) -> dict[str, Any]:
        role = str(kwargs.get("role"))
        num = next(n for n in (1, 2, 3) if f"#{n}" in prompt)
        if role == "implementer":
            launched_tickets.append(num)
            if num == 1:
                ticket_1_failed.set()
                return {
                    "ticket": 1,
                    "workspace": str(repo.resolve() / ".ws" / "t-1"),
                    "verify": "fail",
                    "changed": [],
                    "blocked": "missing credential",
                }
            await asyncio.wait_for(ticket_1_failed.wait(), timeout=2.0)
            await asyncio.sleep(0.02)
            return {
                "ticket": num,
                "workspace": str(repo.resolve() / ".ws" / f"t-{num}"),
                "verify": "pass",
                "changed": [f"f{num}.py"],
            }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    ns_drain, _, _, _ = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": True, "concurrency": 2, "total_max": 5},
        tickets_by_pick=[
            [
                {"number": 1, "title": "FailFast", "size": "S", "expected_files": ["a.py"]},
                {"number": 2, "title": "InFlight", "size": "M", "expected_files": ["b.py"]},
            ],
            [{"number": 3, "title": "NeverLaunch", "size": "S", "expected_files": ["c.py"]}],
        ],
        agent_fn=fake_agent_drain,
    )
    summary = ns_drain["WORKFLOW_SUMMARY"]
    assert summary["stop_reason"] == "needs-human"
    assert summary["processed"] == 1
    assert [s["ticket"] for s in summary["shipped"]] == [2]
    assert summary["needs_human"] == [{"ticket": 1, "reason": "missing credential"}]
    assert 3 not in launched_tickets

    # 2) On MAX_HUMAN_REVIEW_DRAFTS (3): #4 drains cleanly once 3 drafts ship, and #5 never launches
    launched_drafts: list[int] = []
    three_drafts_shipped = asyncio.Event()
    draft_ship_count = 0
    loop_ref: list[asyncio.AbstractEventLoop] = []
    initial_picked = False

    def draft_pick_fn(_cmd: list[str]) -> list[dict[str, Any]]:
        nonlocal initial_picked
        if not initial_picked:
            initial_picked = True
            return [
                {"number": 1, "title": "D1", "size": "S", "expected_files": ["f1.py"]},
                {"number": 2, "title": "D2", "size": "S", "expected_files": ["f2.py"]},
                {"number": 3, "title": "D3", "size": "S", "expected_files": ["f3.py"]},
                {"number": 4, "title": "D4InFlight", "size": "M", "expected_files": ["f4.py"]},
            ]
        # Only expose #5 once 3 drafts have shipped (cap reached)
        if draft_ship_count >= 3:
            return [{"number": 5, "title": "NeverLaunch", "size": "S", "expected_files": ["f5.py"]}]
        return []

    def draft_ship_fn(ticket_num: int, ws_dir: str, _cmd: list[str]) -> dict[str, Any]:
        nonlocal draft_ship_count
        draft_ship_count += 1
        if draft_ship_count >= 3 and loop_ref:
            loop_ref[0].call_soon_threadsafe(three_drafts_shipped.set)
        return {
            "ticket": ticket_num,
            "branch": f"agent/implementer/t-{ticket_num}-ok",
            "ws": ws_dir,
            "pr_url": f"https://example.invalid/{ticket_num}",
            "draft": True,
        }

    async def fake_agent_draft(prompt: str, **kwargs: object) -> dict[str, Any]:
        if not loop_ref:
            loop_ref.append(asyncio.get_running_loop())
        role = str(kwargs.get("role"))
        num = next(n for n in (1, 2, 3, 4, 5) if f"#{n}" in prompt)
        if role == "implementer":
            launched_drafts.append(num)
            if num == 4:
                await asyncio.wait_for(three_drafts_shipped.wait(), timeout=2.0)
            return {
                "ticket": num,
                "workspace": str(repo.resolve() / ".ws" / f"t-{num}"),
                "verify": "pass",
                "changed": [f"f{num}.py"],
            }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    ns_draft, _, _, _ = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": True, "concurrency": 4, "total_max": 10},
        pick_fn=draft_pick_fn,
        agent_fn=fake_agent_draft,
        ship_fn=draft_ship_fn,
    )
    draft_summary = ns_draft["WORKFLOW_SUMMARY"]
    assert draft_summary["stop_reason"] == "human-review-draft-cap"
    assert draft_summary["processed"] == 4
    assert 5 not in launched_drafts


def test_next_batch_isolates_worker_exception_and_lets_active_tasks_finish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)

    # 1) Unhandled exception from agent in #1 during RUN_ALL does not crash #2
    # and drains #3 after marking #1 needs-human
    ticket_1_raised = asyncio.Event()
    launched_tickets: list[int] = []

    async def fake_agent_crash(prompt: str, **kwargs: object) -> dict[str, Any]:
        role = str(kwargs.get("role"))
        num = next(n for n in (1, 2, 3) if f"#{n}" in prompt)
        if role == "implementer":
            launched_tickets.append(num)
            if num == 1:
                ticket_1_raised.set()
                raise RuntimeError("implementer crashed")
            await asyncio.wait_for(ticket_1_raised.wait(), timeout=2.0)
            await asyncio.sleep(0.02)
            return {
                "ticket": num,
                "workspace": str(repo.resolve() / ".ws" / f"t-{num}"),
                "verify": "pass",
                "changed": [f"f{num}.py"],
            }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    ns_crash, _p1, cmd_calls_1, _ph1 = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": True, "concurrency": 2, "total_max": 5},
        tickets_by_pick=[
            [
                {"number": 1, "title": "CrashWorker", "size": "S", "expected_files": ["a.py"]},
                {"number": 2, "title": "HealthyWorker", "size": "M", "expected_files": ["b.py"]},
            ],
            [{"number": 3, "title": "NeverLaunch", "size": "S", "expected_files": ["c.py"]}],
        ],
        agent_fn=fake_agent_crash,
    )

    summary_1 = ns_crash["WORKFLOW_SUMMARY"]
    assert summary_1["stop_reason"] == "needs-human"
    assert summary_1["processed"] == 1
    assert [s["ticket"] for s in summary_1["shipped"]] == [2]
    assert len(summary_1["needs_human"]) == 1
    assert summary_1["needs_human"][0]["ticket"] == 1
    assert "implementer crashed" in summary_1["needs_human"][0]["reason"]
    assert any("agent-gh" in c and "needs-human" in c and "1" in c for c in cmd_calls_1)
    assert 3 not in launched_tickets

    # 2) Unhandled exception during ship in #10 still lets #11 finish and ship
    ticket_10_failed = asyncio.Event()
    loop_ref: list[asyncio.AbstractEventLoop] = []

    def ship_crash(ticket_num: int, ws_dir: str, _cmd: list[str]) -> dict[str, Any]:
        if ticket_num == 10:
            if loop_ref:
                loop_ref[0].call_soon_threadsafe(ticket_10_failed.set)
            raise RuntimeError("ship push failed")
        return {
            "ticket": ticket_num,
            "branch": f"agent/implementer/t-{ticket_num}-ok",
            "ws": ws_dir,
            "pr_url": f"https://example.invalid/{ticket_num}",
        }

    async def fake_agent_ship_crash(prompt: str, **kwargs: object) -> dict[str, Any]:
        if not loop_ref:
            loop_ref.append(asyncio.get_running_loop())
        role = str(kwargs.get("role"))
        num = 10 if "#10" in prompt else 11
        if role == "implementer":
            if num == 11:
                await asyncio.wait_for(ticket_10_failed.wait(), timeout=2.0)
                await asyncio.sleep(0.02)
            return {
                "ticket": num,
                "workspace": str(repo.resolve() / ".ws" / f"t-{num}"),
                "verify": "pass",
                "changed": [f"f{num}.py"],
            }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    ns_ship, _p2, cmd_calls_2, _ph2 = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": False, "concurrency": 2},
        tickets_by_pick=[
            [
                {"number": 10, "title": "ShipCrash", "size": "S", "expected_files": ["x.py"]},
                {"number": 11, "title": "Completes", "size": "S", "expected_files": ["y.py"]},
            ]
        ],
        agent_fn=fake_agent_ship_crash,
        ship_fn=ship_crash,
    )

    summary_2 = ns_ship["WORKFLOW_SUMMARY"]
    assert summary_2["stop_reason"] == "needs-human"
    assert summary_2["processed"] == 1
    assert [s["ticket"] for s in summary_2["shipped"]] == [11]
    assert len(summary_2["needs_human"]) == 1
    assert summary_2["needs_human"][0]["ticket"] == 10
    assert "ship push failed" in summary_2["needs_human"][0]["reason"]
    assert any("agent-gh" in c and "needs-human" in c and "10" in c for c in cmd_calls_2)


def test_next_batch_run_all_syncs_before_respawn_and_records_failed_prs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    _setup_fake_tools(repo)

    shipped_set: set[int] = set()
    sync_count = 0
    pick_count = 0
    synced_after_ship_1 = False
    ticket_3_started = asyncio.Event()
    events: list[str] = []

    def sync_fn(_cmd: list[str]) -> dict[str, Any]:
        nonlocal sync_count, synced_after_ship_1
        sync_count += 1
        events.append(f"sync:{sync_count}")
        if 1 in shipped_set:
            synced_after_ship_1 = True
            return {
                "pulled": True,
                "failed_prs": [{"pr": 88, "ticket": 88, "title": "Broken PR"}],
            }
        return {"pulled": True, "failed_prs": []}

    def pick_fn(_cmd: list[str]) -> list[dict[str, Any]]:
        nonlocal pick_count
        pick_count += 1
        events.append(f"pick:{pick_count}")
        candidates: list[dict[str, Any]] = []
        if 1 not in shipped_set:
            candidates.append({"number": 1, "title": "Blocker", "size": "S", "expected_files": ["a.py"]})
        if 2 not in shipped_set:
            candidates.append({"number": 2, "title": "SlowSibling", "size": "M", "expected_files": ["b.py"]})
        # Ticket #3 only becomes visible after ops.py sync refreshes main/unblocked state post-#1 ship
        if synced_after_ship_1 and 3 not in shipped_set:
            candidates.append({"number": 3, "title": "Downstream", "size": "S", "expected_files": ["a.py"]})
        return candidates

    def ship_fn(ticket_num: int, ws_dir: str, _cmd: list[str]) -> dict[str, Any]:
        shipped_set.add(ticket_num)
        events.append(f"ship:{ticket_num}")
        return {
            "ticket": ticket_num,
            "branch": f"agent/implementer/t-{ticket_num}-ok",
            "ws": ws_dir,
            "pr_url": f"https://example.invalid/{ticket_num}",
        }

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, Any]:
        role = str(kwargs.get("role"))
        num = next(n for n in (1, 2, 3) if f"#{n}" in prompt)
        if role == "implementer":
            events.append(f"impl_start:{num}")
            if num == 3:
                ticket_3_started.set()
            elif num == 2:
                await asyncio.wait_for(ticket_3_started.wait(), timeout=2.0)
            events.append(f"impl_done:{num}")
            return {
                "ticket": num,
                "workspace": str(repo.resolve() / ".ws" / f"t-{num}"),
                "verify": "pass",
                "changed": [f"f{num}.py"],
            }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    ns, _p, _c, _ph = _run_workflow(
        monkeypatch,
        env={"AGENCY_PROJECT_DIR": str(repo)},
        args={"project": str(repo), "run_all": True, "concurrency": 4, "total_max": 10},
        sync_fn=sync_fn,
        pick_fn=pick_fn,
        agent_fn=fake_agent,
        ship_fn=ship_fn,
    )

    summary = ns["WORKFLOW_SUMMARY"]
    assert summary["processed"] == 3
    assert summary["stop_reason"] == "backlog-drained"
    assert summary["needs_human"] == [{"ticket": 88, "reason": "pr-checks-failed"}]
    assert sync_count >= 2
    assert (
        events.index("ship:1")
        < events.index("sync:2")
        < events.index("pick:2")
        < events.index("impl_start:3")
    )
