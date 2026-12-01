"""Tests for deterministic Git/GitHub orchestration CLI (ops.py)."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

OPS_PATH = Path(__file__).resolve().parents[1] / "harness" / ".claude" / "hooks" / "ops.py"


def _load_ops() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ops", OPS_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ops"] = mod
    spec.loader.exec_module(mod)
    return mod


def _git(repo: Path, *args: str) -> None:
    env = os.environ | {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env=env)


def _make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "init")
    _git(repo, "remote", "add", "origin", "git@github.com:alice/demo-repo.git")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    (repo / ".git" / "refs" / "remotes" / "origin" / "HEAD").write_text(
        "ref: refs/remotes/origin/main\n", encoding="utf-8"
    )
    return repo


def _proc(stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


def test_ops_parses_with_python39_syntax() -> None:
    tree = ast.parse(OPS_PATH.read_text(encoding="utf-8"), filename=str(OPS_PATH), feature_version=(3, 9))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in sys.stdlib_module_names
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] in sys.stdlib_module_names


def test_sync_pulls_and_flags_failed_prs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    calls: list[list[str]] = []

    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh"} else None,
    )

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        bin_name = Path(cmd[0]).name
        if bin_name == "agent-git" and cmd[1] == "pull":
            return _proc("Already up to date.\n")
        if bin_name == "agent-gh" and cmd[1:3] == ["pr", "list"]:
            prs = [
                {
                    "number": 55,
                    "title": "Broken PR",
                    "headRefName": "agent/implementer/t-17-fix",
                    "body": "Closes #17",
                    "isDraft": False,
                    "statusCheckRollup": [{"name": "verify", "conclusion": "FAILURE"}],
                },
                {
                    "number": 56,
                    "title": "Passing PR",
                    "headRefName": "agent/implementer/t-18-ok",
                    "body": "Closes #18",
                    "isDraft": False,
                    "statusCheckRollup": [{"name": "verify", "conclusion": "SUCCESS"}],
                },
            ]
            return _proc(json.dumps(prs))
        if bin_name == "agent-gh" and cmd[1:3] == ["issue", "edit"]:
            return _proc("")
        if bin_name == "agent-gh" and cmd[1:3] == ["issue", "list"]:
            return _proc(json.dumps([{"number": 19, "title": "In flight"}]))
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["sync", "--project", str(tmp_path)])
    assert rc == 0
    raw = capsys.readouterr().out.strip()
    assert "\n" not in raw
    data = json.loads(raw)
    assert data["pulled"] is True
    assert len(data["failed_prs"]) == 1
    assert data["failed_prs"][0]["ticket"] == 17
    assert any(Path(c[0]).name == "agent-gh" and c[1:3] == ["issue", "edit"] and "17" in c for c in calls)


def test_pick_reads_codeowners_and_resolves_blockers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "CODEOWNERS").write_text(
        "# comment\n/.claude/ @org/reviewers @alice\n/AGENTS.md @alice\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        ops.shutil, "which", lambda name: "/usr/local/bin/agent-gh" if name == "agent-gh" else None
    )
    list_authors: list[str] = []

    issues = [
        {
            "number": 10,
            "title": "Blocked ticket",
            "labels": [{"name": "ready-for-agent"}],
            "body": "## Expected files\n- a.py\n\n## Blocked by\nBlocked by #9\n\n## Size\nS\n",
        },
        {
            "number": 11,
            "title": "Unblocked after close",
            "labels": [{"name": "ready-for-agent"}],
            "body": "## Expected files\n- b.py\n\n## Blocked by\nBlocked by #8\n\n## Size\nS\n",
        },
        {
            "number": 12,
            "title": "No blockers",
            "labels": [{"name": "ready-for-agent"}],
            "body": "## Expected files\n- c.py\n\n## Blocked by\nnone\n\n## Size\nM\n",
        },
    ]

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd[1:3] == ["issue", "list"]:
            if "--author" in cmd:
                list_authors.append(cmd[cmd.index("--author") + 1])
            return _proc(json.dumps(issues))
        if cmd[1:3] == ["issue", "view"]:
            num = cmd[3]
            state = "OPEN" if num == "9" else "CLOSED"
            return _proc(json.dumps({"state": state}))
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["pick", "--project", str(tmp_path), "--max", "3"])
    assert rc == 0
    assert list_authors == ["alice"]
    raw = capsys.readouterr().out.strip()
    assert "\n" not in raw
    out = json.loads(raw)
    assert [t["number"] for t in out["selected"]] == [12, 11]
    assert out["skipped"] == [{"number": 10, "reason": "blocked", "open_blockers": [9]}]


def test_pick_orders_unblockers_riskiest_smallest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "CODEOWNERS").write_text("* @alice\n", encoding="utf-8")
    monkeypatch.setattr(
        ops.shutil, "which", lambda name: "/usr/local/bin/agent-gh" if name == "agent-gh" else None
    )

    issues = [
        {
            "number": 20,
            "title": "Small leaf",
            "labels": [{"name": "ready-for-agent"}],
            "body": "## Expected files\n- f20.py\n\n## Blocked by\nnone\n\n## Size\nS\n",
        },
        {
            "number": 21,
            "title": "Medium leaf",
            "labels": [{"name": "ready-for-agent"}],
            "body": "## Expected files\n- f21.py\n\n## Blocked by\nnone\n\n## Size\nM\n",
        },
        {
            "number": 22,
            "title": "Risky small",
            "labels": [{"name": "ready-for-agent"}, {"name": "risk:high"}],
            "body": "## Expected files\n- f22.py\n\n## Blocked by\nnone\n\n## Size\nS\n",
        },
        {
            "number": 23,
            "title": "Unblocker small",
            "labels": [{"name": "ready-for-agent"}],
            "body": "## Expected files\n- f23.py\n\n## Blocked by\nnone\n\n## Size\nS\n",
        },
        {
            "number": 24,
            "title": "Dependent",
            "labels": [{"name": "ready-for-agent"}],
            "body": "## Expected files\n- f24.py\n\n## Blocked by\nBlocked by #23\n\n## Size\nM\n",
        },
    ]

    monkeypatch.setattr(ops.subprocess, "run", lambda cmd, **_kw: _proc(json.dumps(issues)))
    rc = ops.main(["pick", "--project", str(tmp_path), "--max", "4"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert [t["number"] for t in out["selected"]] == [23, 22, 21, 20]


def test_pick_enforces_disjoint_expected_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "CODEOWNERS").write_text("* @alice\n", encoding="utf-8")
    monkeypatch.setattr(
        ops.shutil, "which", lambda name: "/usr/local/bin/agent-gh" if name == "agent-gh" else None
    )

    issues = [
        {
            "number": 30,
            "title": "First",
            "labels": [{"name": "ready-for-agent"}],
            "body": "## Expected files\n• `src/api.py`\n• tests/test_api.py\n\n## Size\nM\n",
        },
        {
            "number": 31,
            "title": "Exact overlap",
            "labels": [{"name": "ready-for-agent"}],
            "body": "## Expected files\n- ./src/api.py\n- docs/readme.md\n\n## Size\nM\n",
        },
        {
            "number": 32,
            "title": "Dir overlap",
            "labels": [{"name": "ready-for-agent"}],
            "body": "## Expected files\n- tests/\n\n## Size\nM\n",
        },
        {
            "number": 33,
            "title": "Disjoint",
            "labels": [{"name": "ready-for-agent"}],
            "body": "## Expected files\n- src/cli.py\n\n## Size\nS\n",
        },
    ]

    monkeypatch.setattr(ops.subprocess, "run", lambda cmd, **_kw: _proc(json.dumps(issues)))
    rc = ops.main(["pick", "--project", str(tmp_path), "--max", "2"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert [t["number"] for t in out["selected"]] == [30, 33]
    skipped_nums = {s["number"]: s["reason"] for s in out["skipped"]}
    assert skipped_nums == {31: "file-overlap", 32: "file-overlap"}


@pytest.mark.parametrize("has_agent_gh", [True, False])
def test_claim_swaps_labels_with_gh_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    has_agent_gh: bool,
) -> None:
    ops = _load_ops()
    calls: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        if name == "agent-gh":
            return "/usr/local/bin/agent-gh" if has_agent_gh else None
        if name == "gh":
            return "/usr/bin/gh"
        return None

    monkeypatch.setattr(ops.shutil, "which", fake_which)

    def fake_run(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return _proc("")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["claim", "--project", str(tmp_path), "42"])
    assert rc == 0
    expected_bin = "/usr/local/bin/agent-gh" if has_agent_gh else "/usr/bin/gh"
    assert calls == [
        [
            expected_bin,
            "issue",
            "edit",
            "--remove-label",
            "ready-for-agent",
            "--add-label",
            "in-progress",
            "42",
        ]
    ]
    out = json.loads(capsys.readouterr().out)
    assert out["claimed"] == 42


def test_ship_refuses_protected_paths_modes_and_symlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    repo = _make_repo(tmp_path)

    _git(repo, "switch", "-qc", "t-1-protected", "main")
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".github" / "workflows" / "ci.yml").write_text("on: push\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "protected")

    _git(repo, "switch", "-qc", "t-2-symlink", "main")
    (repo / "badlink").symlink_to("/etc/passwd")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "symlink")

    _git(repo, "switch", "-qc", "t-3-mode", "main")
    os.chmod(repo / "app.py", 0o755)
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "mode")

    _git(repo, "switch", "-q", "main")

    real_run = subprocess.run
    invoked: list[list[str]] = []
    real_which = shutil.which
    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: (
            f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh", "groundhog"} else real_which(name)
        ),
    )

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if Path(cmd[0]).name == "git" and cmd[1] in {"diff", "remote"}:
            return real_run(cmd, **kwargs)  # type: ignore[arg-type]
        invoked.append(cmd)
        return _proc()

    monkeypatch.setattr(ops.subprocess, "run", fake_run)

    for branch, needle in [
        ("t-1-protected", ".github/workflows/ci.yml"),
        ("t-2-symlink", "120000"),
        ("t-3-mode", "mode change"),
    ]:
        rc = ops.main(["ship", "--project", str(repo), "99", branch])
        assert rc != 0
        captured = capsys.readouterr()
        assert needle in (captured.err + captured.out)
        assert invoked == []


def test_ship_autonomous_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    repo = _make_repo(tmp_path)
    _git(repo, "switch", "-qc", "agent/implementer/t-32-ops", "main")
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "work")

    real_run = subprocess.run
    calls: list[list[str]] = []
    pr_body_seen: list[str] = []

    real_which = shutil.which
    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: (
            f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh", "groundhog"} else real_which(name)
        ),
    )

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if Path(cmd[0]).name == "git" and cmd[1] in {"diff", "remote"}:
            return real_run(cmd, **kwargs)  # type: ignore[arg-type]
        calls.append(cmd)
        name = Path(cmd[0]).name
        if name == "groundhog":
            return _proc("Repo policies:\n  alice/other-repo: human-review\n")
        if name == "agent-git" and cmd[1] == "push":
            return _proc("")
        if name == "agent-gh" and cmd[1:3] == ["issue", "view"]:
            return _proc(json.dumps({"title": "Add ops CLI"}))
        if name == "agent-gh" and cmd[1:3] == ["pr", "create"]:
            bf = cmd[cmd.index("--body-file") + 1]
            pr_body_seen.append(Path(bf).read_text(encoding="utf-8"))
            return _proc("https://github.com/alice/demo-repo/pull/101\n")
        if name == "agent-gh" and cmd[1:3] == ["pr", "merge"]:
            return _proc("")
        if name == "agent-gh" and cmd[1:3] == ["issue", "edit"]:
            return _proc("")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["ship", "--project", str(repo), "32", "agent/implementer/t-32-ops"])
    assert rc == 0
    assert pr_body_seen and "Closes #32" in pr_body_seen[0]
    assert any(Path(c[0]).name == "agent-git" and c[1:4] == ["push", "-u", "origin"] for c in calls)
    create_cmd = next(c for c in calls if Path(c[0]).name == "agent-gh" and c[1:3] == ["pr", "create"])
    assert "--draft" not in create_cmd
    assert "needs-human-review" not in create_cmd
    assert "agent-authored" in create_cmd
    merge_cmd = next(c for c in calls if Path(c[0]).name == "agent-gh" and c[1:3] == ["pr", "merge"])
    assert "--squash" in merge_cmd and "--auto" in merge_cmd and "--delete-branch" in merge_cmd
    edit_cmd = next(c for c in calls if Path(c[0]).name == "agent-gh" and c[1:3] == ["issue", "edit"])
    assert "--remove-label" in edit_cmd and "in-progress" in edit_cmd
    out = json.loads(capsys.readouterr().out)
    assert out["policy"] == "autonomous" and out["merged_queued"] is True


def test_ship_human_review_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    repo = _make_repo(tmp_path)
    _git(repo, "switch", "-qc", "agent/implementer/t-33-hr", "main")
    (repo / "app.py").write_text("x = 3\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "work")

    real_run = subprocess.run
    calls: list[list[str]] = []
    pr_body_seen: list[str] = []

    real_which = shutil.which
    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: (
            f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh", "groundhog"} else real_which(name)
        ),
    )

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if Path(cmd[0]).name == "git" and cmd[1] in {"diff", "remote"}:
            return real_run(cmd, **kwargs)  # type: ignore[arg-type]
        calls.append(cmd)
        name = Path(cmd[0]).name
        if name == "groundhog":
            return _proc("Repo policies:\n  alice/demo-repo: human-review\n")
        if name == "agent-git" and cmd[1] == "push":
            return _proc("")
        if name == "agent-gh" and cmd[1:3] == ["issue", "view"]:
            return _proc(json.dumps({"title": "Human review ticket"}))
        if name == "agent-gh" and cmd[1:3] == ["pr", "create"]:
            bf = cmd[cmd.index("--body-file") + 1]
            pr_body_seen.append(Path(bf).read_text(encoding="utf-8"))
            return _proc("https://github.com/alice/demo-repo/pull/102\n")
        if name == "agent-gh" and cmd[1:3] == ["issue", "edit"]:
            return _proc("")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["ship", "--project", str(repo), "33", "agent/implementer/t-33-hr"])
    assert rc == 0
    assert pr_body_seen and "Closes #33" in pr_body_seen[0]
    assert not any(Path(c[0]).name == "agent-gh" and c[1:3] == ["pr", "merge"] for c in calls)
    create_cmd = next(c for c in calls if Path(c[0]).name == "agent-gh" and c[1:3] == ["pr", "create"])
    assert "--draft" in create_cmd
    assert "needs-human-review" in create_cmd
    assert "agent-authored" in create_cmd
    edit_cmd = next(c for c in calls if Path(c[0]).name == "agent-gh" and c[1:3] == ["issue", "edit"])
    assert "--remove-label" in edit_cmd and "in-progress" in edit_cmd
    assert "--add-label" in edit_cmd and "needs-human" in edit_cmd
    out = json.loads(capsys.readouterr().out)
    assert out["policy"] == "human-review" and out["draft"] is True and out["merged_queued"] is False


def test_ship_refuses_default_branch_and_reads_config_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    repo = _make_repo(tmp_path)

    for bad_branch in ("main", "HEAD", "@"):
        rc = ops.main(["ship", "--project", str(repo), "34", bad_branch])
        assert rc != 0
        assert "never push" in capsys.readouterr().err

    cfg = tmp_path / "agent-git.json"
    cfg.write_text(json.dumps({"repo_policies": {"alice/demo-repo": "human-review"}}), encoding="utf-8")
    monkeypatch.setenv("GROUNDHOG_AGENT_GIT_CONFIG", str(cfg))
    real_which = shutil.which
    monkeypatch.setattr(ops.shutil, "which", lambda name: None if name == "groundhog" else real_which(name))
    assert ops.detect_repo_policy(repo) == "human-review"


def test_pick_includes_groundhog_agent_bot_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "CODEOWNERS").write_text("* @alice\n", encoding="utf-8")

    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: f"/usr/local/bin/{name}" if name in {"agent-gh", "groundhog"} else None,
    )
    list_authors: list[str] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        bin_name = Path(cmd[0]).name
        if bin_name == "groundhog" and cmd[1:3] == ["agent-git", "status"]:
            return _proc(
                "App ID:          5944418\n"
                "Bot committer:   gofastercloud-agent[bot] <8168910+alice@users.noreply.github.com>\n"
            )
        if bin_name == "agent-gh" and cmd[1:3] == ["issue", "list"]:
            author = cmd[cmd.index("--author") + 1]
            list_authors.append(author)
            if author == "app/gofastercloud-agent":
                return _proc(
                    json.dumps(
                        [
                            {
                                "number": 44,
                                "title": "Bot-authored ticket",
                                "labels": [{"name": "ready-for-agent"}],
                                "body": (
                                    "## Expected files\n- docs/index.html\n\n"
                                    "## Blocked by\nnone\n\n## Size\nM\n"
                                ),
                            }
                        ]
                    )
                )
            return _proc("[]")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["pick", "--project", str(tmp_path), "--max", "3"])
    assert rc == 0
    assert list_authors == ["alice", "app/gofastercloud-agent"]
    out = json.loads(capsys.readouterr().out.strip())
    assert out["owners"] == ["alice", "app/gofastercloud-agent"]
    assert [t["number"] for t in out["selected"]] == [44]
