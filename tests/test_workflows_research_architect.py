"""Tests for research_batch and architect_audit workflows, installation, and skill routing."""

from __future__ import annotations

import ast
import asyncio
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / "harness"
WORKFLOWS = HARNESS / "runtime" / "workflows"


def _load_installer() -> ModuleType:
    spec = importlib.util.spec_from_file_location("install_wra", ROOT / "install.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["install_wra"] = mod
    spec.loader.exec_module(mod)
    return mod


installer = _load_installer()


def _make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    return repo


def test_workflow_templates_compile_with_top_level_await() -> None:
    for name, expected_summary in (
        ("research_batch.py.tmpl", "RESEARCH_SUMMARY"),
        ("architect_audit.py.tmpl", "ARCHITECT_SUMMARY"),
    ):
        tmpl = WORKFLOWS / name
        assert tmpl.is_file(), f"missing {tmpl}"
        src = tmpl.read_text(encoding="utf-8")
        assert "Dave" not in src
        for lineno, line in enumerate(src.splitlines(), 1):
            assert not line.endswith((" ", "\t")), f"{tmpl}:{lineno} has trailing whitespace"
        code = compile(src, str(tmpl), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
        assert code is not None
        assert "parallel(" in src
        assert expected_summary in src


def test_installer_installs_research_and_architect_workflows(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    installer.install(repo)

    for tmpl_name, dst_name in (
        ("research_batch.py.tmpl", "research_batch.py"),
        ("architect_audit.py.tmpl", "architect_audit.py"),
    ):
        dst = repo / ".agents" / "workflows" / dst_name
        src = WORKFLOWS / tmpl_name
        assert dst.is_file(), f"missing installed workflow {dst_name}"
        assert dst.read_bytes() == src.read_bytes()


def test_research_batch_workflow_executes_parallel_tracks_and_outputs_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _make_repo(tmp_path)
    installer.install(repo)
    wf = repo / ".agents" / "workflows" / "research_batch.py"
    code = compile(wf.read_text(encoding="utf-8"), str(wf), "exec", ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)

    agent_calls: list[dict[str, object]] = []
    parallel_batches: list[int] = []
    phases: list[str] = []

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, object] | str:
        agent_calls.append({"prompt": prompt, **kwargs})
        if "Codebase" in prompt:
            return json.dumps(
                {
                    "track": "Codebase patterns",
                    "findings": ["Uses stdlib only in hooks/kb.py:12"],
                    "citations": ["harness/.claude/hooks/kb.py:12"],
                    "gaps": [],
                }
            )
        return {
            "track": "Official docs",
            "findings": ["Python 3.12 supports PyCF_ALLOW_TOP_LEVEL_AWAIT"],
            "citations": ["https://docs.python.org/3/library/ast.html"],
            "gaps": ["No benchmark for >100 tracks"],
        }

    async def fake_parallel(items: list[object], fn: object) -> list[object]:
        parallel_batches.append(len(items))
        return [await fn(item) for item in items]  # type: ignore[operator]

    ns: dict[str, object] = {
        "args": {
            "question": "Compare top-level await workflow execution",
            "tracks": [
                {"track": "Official docs", "angle": "Python AST & asyncio docs", "role": "researcher"},
                {"track": "Codebase patterns", "angle": "Existing workflow hooks", "role": "scout"},
            ],
            "max_steps": 9,
            "project": str(repo),
        },
        "agent": fake_agent,
        "parallel": fake_parallel,
        "phase": phases.append,
    }
    asyncio.run(eval(code, ns))

    summary = ns["RESEARCH_SUMMARY"]
    assert isinstance(summary, dict)
    assert summary["question"] == "Compare top-level await workflow execution"
    assert summary["max_steps"] == 9
    assert Path(str(summary["project"])) == repo.resolve()
    assert parallel_batches == [2]
    assert len(agent_calls) == 2

    for call in agent_calls:
        assert "workspace" not in call
        assert "9" in str(call["prompt"])
        schema = call["schema"]
        assert isinstance(schema, dict)
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == {"track", "findings", "citations", "gaps"}
        assert set(schema["properties"].keys()) == {"track", "findings", "citations", "gaps"}

    assert agent_calls[0]["role"] == "researcher"
    assert agent_calls[0]["model"] == "inherit"
    assert agent_calls[1]["role"] == "scout"
    assert agent_calls[1]["model"] == "flash"

    tracks = summary["tracks"]
    assert isinstance(tracks, list) and len(tracks) == 2
    assert tracks[0]["track"] == "Official docs"
    assert tracks[1]["track"] == "Codebase patterns"

    printed = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert printed == summary


def test_research_batch_workflow_defaults_tracks_from_question(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    wf = WORKFLOWS / "research_batch.py.tmpl"
    code = compile(wf.read_text(encoding="utf-8"), str(wf), "exec", ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)

    calls: list[dict[str, object]] = []

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, object]:
        calls.append({"prompt": prompt, **kwargs})
        return {"track": "auto", "findings": ["ok"], "citations": ["src"], "gaps": []}

    async def fake_parallel(items: list[object], fn: object) -> list[object]:
        return [await fn(item) for item in items]  # type: ignore[operator]

    ns: dict[str, object] = {
        "args": {"question": "Evaluate SQLite FTS5 vs BM25", "project": str(repo)},
        "agent": fake_agent,
        "parallel": fake_parallel,
    }
    asyncio.run(eval(code, ns))
    summary = ns["RESEARCH_SUMMARY"]
    assert isinstance(summary, dict)
    assert len(calls) >= 2
    assert len(summary["tracks"]) == len(calls)  # type: ignore[arg-type]


def test_architect_audit_workflow_computes_git_churn_and_audits_hotspots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _make_repo(tmp_path)
    installer.install(repo)
    wf = repo / ".agents" / "workflows" / "architect_audit.py"
    code = compile(wf.read_text(encoding="utf-8"), str(wf), "exec", ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)

    git_cmds: list[list[str]] = []
    agent_calls: list[dict[str, object]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        git_cmds.append(cmd)
        assert Path(str(kwargs.get("cwd"))) == repo.resolve()
        stdout = "\n".join(
            [
                "harness/core/a.py",
                "harness/core/b.py",
                "",
                "harness/core/a.py",
                "harness/core/c.py",
                "harness/core/a.py",
                "harness/core/b.py",
                "harness/core/d.py",
            ]
        )
        return subprocess.CompletedProcess(cmd, 0, stdout, "")

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, object]:
        agent_calls.append({"prompt": prompt, **kwargs})
        target = "harness/core/a.py" if "harness/core/a.py" in prompt else "harness/core/b.py"
        return {
            "file": target,
            "symptom": f"{target}:10 leaks internal flags to callers",
            "deepening_move": "Hide flag normalization inside helper",
            "risk": "low",
            "size": "S",
        }

    async def fake_parallel(items: list[object], fn: object) -> list[object]:
        return [await fn(item) for item in items]  # type: ignore[operator]

    monkeypatch.setattr(subprocess, "run", fake_run)
    ns: dict[str, object] = {
        "args": {"path": "harness/core", "days": 60, "max_hotspots": 2, "project": str(repo)},
        "agent": fake_agent,
        "parallel": fake_parallel,
        "phase": lambda _n: None,
    }
    asyncio.run(eval(code, ns))

    assert len(git_cmds) == 1
    assert git_cmds[0][:3] == ["git", "log", "--since=60 days ago"]
    assert "--name-only" in git_cmds[0]
    assert "harness/core" in git_cmds[0]

    assert len(agent_calls) == 2
    assert "harness/core/a.py" in str(agent_calls[0]["prompt"])
    assert "harness/core/b.py" in str(agent_calls[1]["prompt"])

    for call in agent_calls:
        assert call["role"] == "scout"
        assert call["model"] == "flash"
        assert "workspace" not in call
        schema = call["schema"]
        assert isinstance(schema, dict)
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == {"file", "symptom", "deepening_move", "risk", "size"}
        assert set(schema["properties"].keys()) == {"file", "symptom", "deepening_move", "risk", "size"}

    summary = ns["ARCHITECT_SUMMARY"]
    assert isinstance(summary, dict)
    assert summary["path"] == "harness/core"
    assert summary["days"] == 60
    assert summary["max_hotspots"] == 2
    assert summary["hotspots"] == [
        {"file": "harness/core/a.py", "commits": 3},
        {"file": "harness/core/b.py", "commits": 2},
    ]
    candidates = summary["candidates"]
    assert isinstance(candidates, list) and len(candidates) == 2
    assert candidates[0]["file"] == "harness/core/a.py"
    assert candidates[1]["file"] == "harness/core/b.py"

    printed = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert printed == summary


def test_architect_audit_workflow_handles_empty_git_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_repo(tmp_path)
    wf = WORKFLOWS / "architect_audit.py.tmpl"
    code = compile(wf.read_text(encoding="utf-8"), str(wf), "exec", ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **_: subprocess.CompletedProcess(cmd, 0, "", ""),
    )

    called = False

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, object]:
        nonlocal called
        called = True
        return {}

    async def fake_parallel(items: list[object], fn: object) -> list[object]:
        return [await fn(item) for item in items]  # type: ignore[operator]

    ns: dict[str, object] = {
        "args": {"project": str(repo)},
        "agent": fake_agent,
        "parallel": fake_parallel,
    }
    asyncio.run(eval(code, ns))
    assert not called
    summary = ns["ARCHITECT_SUMMARY"]
    assert isinstance(summary, dict)
    assert summary["hotspots"] == []
    assert summary["candidates"] == []


def test_research_and_architect_skills_document_runtime_routing() -> None:
    research = (HARNESS / "core" / "skills" / "research" / "SKILL.md").read_text(encoding="utf-8")
    assert "## Routing by runtime" in research
    assert "Antigravity" in research and "run_workflow" in research and "Args" in research
    assert ".agents/workflows/research_batch.py" in research
    assert "RESEARCH_SUMMARY" in research
    assert "Claude Code" in research and "Codex" in research

    architect = (HARNESS / "core" / "skills" / "architect" / "SKILL.md").read_text(encoding="utf-8")
    assert "## Routing by runtime" in architect
    assert "Antigravity" in architect and "run_workflow" in architect and "Args" in architect
    assert ".agents/workflows/architect_audit.py" in architect
    assert "ARCHITECT_SUMMARY" in architect
    assert "Claude Code" in architect and "Codex" in architect


def test_workflow_templates_contain_zero_vendor_strings() -> None:
    forbidden = ("agy", "antigravity", "claude", "codex")
    for name in ("next_batch.py.tmpl", "research_batch.py.tmpl", "architect_audit.py.tmpl"):
        tmpl = WORKFLOWS / name
        assert tmpl.is_file(), f"missing {tmpl}"
        lower = tmpl.read_text(encoding="utf-8").lower()
        for term in forbidden:
            assert term not in lower, f"{name} still contains vendor string {term!r}"
