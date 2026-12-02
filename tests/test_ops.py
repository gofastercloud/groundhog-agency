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

OPS_PATH = Path(__file__).resolve().parents[1] / "harness" / "tools" / "ops.py"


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


WORKSPACE_PATH = Path(__file__).resolve().parents[1] / "harness" / "tools" / "workspace.py"


def _load_workspace() -> ModuleType:
    spec = importlib.util.spec_from_file_location("workspace_for_ops_test", WORKSPACE_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["workspace_for_ops_test"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_ship_ws_graphql_autonomous_and_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import base64

    ops = _load_ops()
    ws_mod = _load_workspace()
    repo = _make_repo(tmp_path)
    (repo / "old.txt").write_text("remove me\n", encoding="utf-8")
    _git(repo, "add", "old.txt")
    _git(repo, "commit", "-qm", "add old")

    created = ws_mod.create_workspace(repo, 120)
    base_sha = created["base_commit"]
    ws_dir = Path(created["ws_dir"])
    (ws_dir / "app.py").write_text("x = 42\n", encoding="utf-8")
    (ws_dir / "new.txt").write_text("hello graphql\n", encoding="utf-8")
    (ws_dir / "old.txt").unlink()

    real_run = subprocess.run
    real_which = shutil.which
    calls: list[list[str]] = []
    graphql_payloads: list[dict[str, object]] = []
    ref_calls: list[list[str]] = []

    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: (
            f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh", "groundhog"} else real_which(name)
        ),
    )

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if Path(cmd[0]).name == "git":
            return real_run(cmd, **kwargs)  # type: ignore[arg-type]
        calls.append(cmd)
        name = Path(cmd[0]).name
        if name == "groundhog":
            return _proc("Repo policies:\n  alice/other-repo: human-review\n")
        if name == "agent-gh" and cmd[1:3] == ["issue", "view"]:
            return _proc(json.dumps({"title": "Add GraphQL shipping"}))
        if name == "agent-gh" and cmd[1] == "api" and "graphql" not in cmd:
            ref_calls.append(cmd)
            return _proc(json.dumps({"ref": "refs/heads/agent/implementer/t-120-add-graphql-shipping"}))
        if name == "agent-gh" and cmd[1:3] == ["api", "graphql"]:
            raw_in = kwargs.get("input")
            assert isinstance(raw_in, str)
            graphql_payloads.append(json.loads(raw_in))
            return _proc(json.dumps({"data": {"createCommitOnBranch": {"commit": {"oid": "deadbeef"}}}}))
        if name == "agent-gh" and cmd[1:3] == ["pr", "create"]:
            return _proc("https://github.com/alice/demo-repo/pull/201\n")
        if name == "agent-gh" and cmd[1:3] == ["pr", "merge"]:
            return _proc("")
        if name == "agent-gh" and cmd[1:3] == ["issue", "edit"]:
            return _proc("")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["ship", "--project", str(repo), "120", "--ws", str(ws_dir)])
    assert rc == 0
    assert not ws_dir.exists()

    assert len(ref_calls) == 1
    assert "repos/alice/demo-repo/git/refs" in ref_calls[0]
    assert f"sha={base_sha}" in ref_calls[0]
    assert "ref=refs/heads/agent/implementer/t-120-add-graphql-shipping" in ref_calls[0]

    assert len(graphql_payloads) == 1
    gql = graphql_payloads[0]
    assert "createCommitOnBranch" in str(gql["query"])
    gql_input = gql["variables"]["input"]  # type: ignore[index]
    assert gql_input["branch"] == {
        "repositoryNameWithOwner": "alice/demo-repo",
        "branchName": "agent/implementer/t-120-add-graphql-shipping",
    }
    assert gql_input["expectedHeadOid"] == base_sha
    additions = {a["path"]: base64.b64decode(a["contents"]) for a in gql_input["fileChanges"]["additions"]}
    assert additions == {"app.py": b"x = 42\n", "new.txt": b"hello graphql\n"}
    assert gql_input["fileChanges"]["deletions"] == [{"path": "old.txt"}]
    assert not any(Path(c[0]).name == "agent-git" and c[1] == "push" for c in calls)

    out = json.loads(capsys.readouterr().out)
    assert out["commit_method"] == "graphql"
    assert out["policy"] == "autonomous"
    assert out["merged_queued"] is True
    assert out["branch"] == "agent/implementer/t-120-add-graphql-shipping"


def test_ship_ws_refuses_protected_paths_modes_and_symlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    ws_mod = _load_workspace()
    repo = _make_repo(tmp_path)

    ws1 = Path(ws_mod.create_workspace(repo, 130)["ws_dir"])
    (ws1 / ".github" / "workflows").mkdir(parents=True)
    (ws1 / ".github" / "workflows" / "ci.yml").write_text("on: push\n", encoding="utf-8")

    ws2 = Path(ws_mod.create_workspace(repo, 131)["ws_dir"])
    (ws2 / "badlink").symlink_to("/etc/passwd")

    real_run = subprocess.run
    invoked: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if Path(cmd[0]).name == "git":
            return real_run(cmd, **kwargs)  # type: ignore[arg-type]
        invoked.append(cmd)
        return _proc()

    monkeypatch.setattr(ops.subprocess, "run", fake_run)

    for ticket, ws_dir, needle in [
        ("130", ws1, ".github/workflows/ci.yml"),
        ("131", ws2, "120000"),
    ]:
        rc = ops.main(["ship", "--project", str(repo), ticket, "--ws", str(ws_dir)])
        assert rc != 0
        captured = capsys.readouterr()
        assert needle in (captured.err + captured.out)
        assert invoked == []
        assert ws_dir.exists()

    # Pure executable-bit toggles are permitted; submodules, symlinks, and other mode changes stay blocked.
    assert (
        ops._workspace_diff_problems(
            {
                "changed_files": ["run.sh", "lib.py"],
                "mode_changes": [
                    {"path": "run.sh", "old_mode": "100644", "new_mode": "100755"},
                    {"path": "lib.py", "old_mode": "100755", "new_mode": "100644"},
                ],
            }
        )
        == []
    )
    for bad_diff, expected_needle in [
        ({"symlinks": ["badlink"]}, "120000"),
        ({"mode_changes": [{"path": "sub", "old_mode": "100644", "new_mode": "160000"}]}, "160000"),
        ({"mode_changes": [{"path": "weird", "old_mode": "100644", "new_mode": "100600"}]}, "mode change"),
    ]:
        problems = ops._workspace_diff_problems(bad_diff)
        assert problems and expected_needle in problems[0]


@pytest.mark.parametrize(
    "trigger", ["mode_changes", "file_count", "payload_size", "standalone_gh", "graphql_error"]
)
def test_ship_ws_fallback_triggers_and_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], trigger: str
) -> None:
    ops = _load_ops()
    ws_mod = _load_workspace()
    repo = _make_repo(tmp_path)

    ws_dir = Path(ws_mod.create_workspace(repo, 140)["ws_dir"])
    if trigger == "mode_changes":
        os.chmod(ws_dir / "app.py", 0o755)
    elif trigger == "file_count":
        for i in range(51):
            (ws_dir / f"f_{i:02d}.txt").write_text(f"v={i}\n", encoding="utf-8")
    elif trigger == "payload_size":
        monkeypatch.setattr(ops, "GRAPHQL_MAX_PAYLOAD_BYTES", 1024)
        (ws_dir / "big.txt").write_text("a" * 2048, encoding="utf-8")
    elif trigger in {"standalone_gh", "graphql_error"}:
        (ws_dir / "app.py").write_text("x = 99\n", encoding="utf-8")

    real_run = subprocess.run
    real_which = shutil.which
    calls: list[list[str]] = []
    push_cwds: list[Path] = []

    def fake_which(name: str) -> str | None:
        if trigger == "standalone_gh":
            if name == "agent-gh":
                return None
            if name in {"gh", "agent-git", "groundhog"}:
                return f"/usr/local/bin/{name}"
            return real_which(name)
        if name in {"agent-git", "agent-gh", "groundhog"}:
            return f"/usr/local/bin/{name}"
        return real_which(name)

    monkeypatch.setattr(ops.shutil, "which", fake_which)

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        name = Path(cmd[0]).name
        if name == "git":
            return real_run(cmd, **kwargs)  # type: ignore[arg-type]
        calls.append(cmd)
        if name == "groundhog":
            return _proc("Repo policies:\n  alice/demo-repo: human-review\n")
        if name in {"agent-gh", "gh"} and cmd[1:3] == ["issue", "view"]:
            return _proc(json.dumps({"title": f"Fallback {trigger}"}))
        if trigger == "graphql_error" and name == "agent-gh" and cmd[1] == "api" and "graphql" not in cmd:
            return _proc(json.dumps({"ref": "refs/heads/agent/implementer/t-140-fallback-graphql-error"}))
        if trigger == "graphql_error" and name == "agent-gh" and cmd[1:3] == ["api", "graphql"]:
            return _proc(json.dumps({"errors": [{"message": "mutation unavailable"}]}))
        if name == "agent-git" and cmd[1] == "commit":
            assert "-c" not in cmd
            return real_run(
                [
                    "git",
                    "-c",
                    "user.name=groundhog-agent",
                    "-c",
                    "user.email=agent@groundhog.local",
                    "-c",
                    "commit.gpgsign=false",
                    *cmd[1:],
                ],
                **kwargs,  # type: ignore[arg-type]
            )
        if name == "agent-git" and cmd[1] == "push":
            push_cwds.append(Path(str(kwargs.get("cwd"))))
            return _proc("")
        if name in {"agent-gh", "gh"} and cmd[1:3] == ["pr", "create"]:
            return _proc("https://github.com/alice/demo-repo/pull/202\n")
        if name in {"agent-gh", "gh"} and cmd[1:3] == ["issue", "edit"]:
            return _proc("")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["ship", "--project", str(repo), "140", "--ws", str(ws_dir)])
    assert rc == 0
    assert not ws_dir.exists()
    if trigger != "graphql_error":
        assert not any("graphql" in c for c in calls)
    assert len(push_cwds) == 1
    assert push_cwds[0].resolve() != repo.resolve()
    assert not push_cwds[0].exists()  # temp dir cleaned up
    st = subprocess.run(
        ["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True
    )
    assert st.stdout.strip() == ""  # main checkout untouched

    out = json.loads(capsys.readouterr().out)
    assert out["commit_method"] == "git-fallback"
    assert out["policy"] == "human-review"
    assert out["draft"] is True
    assert out["merged_queued"] is False


def test_ops_claim_and_ship_accept_harness_and_turns_and_read_agy_turns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for var in (
        "AGENCY_HARNESS",
        "AGENCY_TURNS",
        "ANTIGRAVITY_CONVERSATION_ID",
        "ANTIGRAVITY_AGENT",
        "AGY_CONVERSATION_ID",
        "CLAUDE_PROJECT_DIR",
        "CLAUDE_CODE_ENTRYPOINT",
        "CLAUDECODE",
        "CODEX_CI",
        "CODEX_SANDBOX",
        "CODEX_THREAD_ID",
    ):
        monkeypatch.delenv(var, raising=False)

    ops = _load_ops()
    agency = tmp_path / ".agency"
    monkeypatch.setenv("AGENCY_HOME", str(agency))
    repo = _make_repo(tmp_path)
    _git(repo, "switch", "-qc", "agent/implementer/t-88-telemetry", "main")
    (repo / "app.py").write_text("x = 88\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "telemetry")

    (repo / ".agency").mkdir(parents=True)
    (repo / ".agency" / "turns-ticket-88.json").write_text(
        json.dumps({"turns": 12, "label": "t-88", "updatedAt": 100.0}),
        encoding="utf-8",
    )

    real_run = subprocess.run
    real_which = shutil.which
    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh"} else real_which(name),
    )

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if Path(cmd[0]).name == "git" and cmd[1] in {"diff", "remote"}:
            return real_run(cmd, **kwargs)  # type: ignore[arg-type]
        name = Path(cmd[0]).name
        if name == "agent-git" and cmd[1] == "push":
            return _proc("")
        if name == "agent-gh" and cmd[1:3] == ["issue", "edit"]:
            return _proc("")
        if name == "agent-gh" and cmd[1:3] == ["pr", "create"]:
            return _proc("https://github.com/alice/demo-repo/pull/880\n")
        if name == "agent-gh" and cmd[1:3] == ["pr", "merge"]:
            return _proc("")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)

    # 1. claim with explicit --harness and --turns
    assert ops.main(["claim", "88", "--project", str(repo), "--harness", "agy", "--turns", "3"]) == 0
    capsys.readouterr()

    # 2. ship with explicit --harness and omitted --turns -> auto-reads .agency/agy-turns-ticket-88.json (12)
    assert (
        ops.main(
            [
                "ship",
                "88",
                "agent/implementer/t-88-telemetry",
                "--project",
                str(repo),
                "--title",
                "Telemetry ticket",
                "--policy",
                "autonomous",
                "--harness",
                "agy",
            ]
        )
        == 0
    )
    capsys.readouterr()

    # 3. agency-ops board --cli shows real harness and turn count
    assert ops.main(["board", "--cli", "--agency-dir", str(agency)]) == 0
    board_out = capsys.readouterr().out
    assert "agy" in board_out
    assert "12t" in board_out or "12" in board_out

    board = ops._load_board()
    assert board is not None
    conn = board.open_db(agency_dir=agency)
    try:
        row = conn.execute(
            "SELECT harness, turns FROM tickets WHERE repo_slug = ? AND ticket = ?",
            ("alice/demo-repo", 88),
        ).fetchone()
        assert row == ("agy", 12)
        ev_rows = conn.execute(
            "SELECT event, harness, turns FROM events WHERE repo_slug = ? AND ticket = ? ORDER BY id",
            ("alice/demo-repo", 88),
        ).fetchall()
        assert ev_rows == [("claimed", "agy", 3), ("shipped", "agy", 12)]
    finally:
        conn.close()


def test_ops_sync_and_board_backfill_unknown_repo_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    agency = tmp_path / ".agency"
    monkeypatch.setenv("AGENCY_HOME", str(agency))

    (tmp_path / "a").mkdir()
    repo_a = _make_repo(tmp_path / "a")
    _git(repo_a, "remote", "set-url", "origin", "git@github.com:alice/alpha-repo.git")
    (tmp_path / "b").mkdir()
    repo_b = _make_repo(tmp_path / "b")
    _git(repo_b, "remote", "set-url", "origin", "git@github.com:alice/beta-repo.git")

    cfg = tmp_path / "agent-git.json"
    cfg.write_text(
        json.dumps({"repo_policies": {"alice/alpha-repo": "human-review", "alice/beta-repo": "autonomous"}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("GROUNDHOG_AGENT_GIT_CONFIG", str(cfg))

    board = ops._load_board()
    assert board is not None
    board.register_repo(repo_a, slug="alice/alpha-repo", policy="unknown", agency_dir=agency)
    board.register_repo(repo_b, slug="alice/beta-repo", policy="unknown", agency_dir=agency)

    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh"} else None,
    )

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        bin_name = Path(cmd[0]).name
        if bin_name == "agent-git" and cmd[1] == "pull":
            return _proc("Already up to date.\n")
        if bin_name == "agent-gh" and cmd[1:3] in (["pr", "list"], ["issue", "list"]):
            return _proc("[]")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)

    # 1. sync backfills repo_a from unknown -> human-review
    assert ops.main(["sync", "--project", str(repo_a)]) == 0
    capsys.readouterr()
    assert board.get_repo_policy("alice/alpha-repo", agency_dir=agency) == "human-review"
    assert board.get_repo_policy("alice/beta-repo", agency_dir=agency) == "unknown"

    # 2. board --cli backfills remaining unknown repo_b -> autonomous
    assert ops.main(["board", "--cli", "--agency-dir", str(agency)]) == 0
    capsys.readouterr()
    assert board.get_repo_policy("alice/beta-repo", agency_dir=agency) == "autonomous"

    repos = {r["slug"]: r["policy"] for r in board.load_repos(agency_dir=agency)}
    assert repos["alice/alpha-repo"] == "human-review"
    assert repos["alice/beta-repo"] == "autonomous"


def test_sync_reconciles_merged_prs_to_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    agency = tmp_path / "agency"
    repo = tmp_path / "demo-repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    (repo / ".git" / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:alice/demo-repo.git\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("AGENCY_HOME", str(agency))

    board = ops._load_board()
    assert board is not None
    board.record_event(
        repo_slug="alice/demo-repo",
        ticket=42,
        event="shipped",
        title="Shipped feature",
        pr_url="https://github.com/alice/demo-repo/pull/45",
        agency_dir=agency,
    )
    assert board.list_active_tickets("alice/demo-repo", agency_dir=agency) == {42}

    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh"} else None,
    )

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        bin_name = Path(cmd[0]).name
        if bin_name == "agent-git" and cmd[1] == "pull":
            return _proc("Already up to date.\n")
        if bin_name == "agent-gh" and cmd[1:3] == ["pr", "list"] and "merged" in cmd:
            return _proc(
                json.dumps(
                    [
                        {
                            "number": 45,
                            "title": "Shipped feature (#42)",
                            "headRefName": "agent/implementer/t-42-feature",
                            "body": "Closes #42",
                            "url": "https://github.com/alice/demo-repo/pull/45",
                            "mergedAt": "2026-12-02T01:00:00Z",
                        }
                    ]
                )
            )
        if bin_name == "agent-gh" and cmd[1:3] in (["pr", "list"], ["issue", "list"]):
            return _proc("[]")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["sync", "--project", str(repo)])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["merged_tickets"] == [42]
    assert board.list_active_tickets("alice/demo-repo", agency_dir=agency) == set()


def test_ship_falls_back_when_auto_merge_is_not_allowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    agency = tmp_path / "agency"
    monkeypatch.setenv("AGENCY_HOME", str(agency))
    repo = _make_repo(tmp_path)
    _git(repo, "switch", "-qc", "agent/implementer/t-11-sfx", "main")
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "work")

    real_run = subprocess.run
    real_which = shutil.which
    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: (
            f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh", "groundhog"} else real_which(name)
        ),
    )

    merge_calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if Path(cmd[0]).name == "git" and cmd[1] in {"diff", "remote"}:
            return real_run(cmd, **kwargs)  # type: ignore[arg-type]
        bin_name = Path(cmd[0]).name
        if bin_name == "groundhog":
            return _proc("Repo policies:\n  alice/other-repo: human-review\n")
        if bin_name == "agent-git" and cmd[1] == "push":
            return _proc("")
        if bin_name == "agent-gh" and cmd[1:3] == ["issue", "view"]:
            return _proc(json.dumps({"title": "Add SFX"}))
        if bin_name == "agent-gh" and cmd[1:3] == ["pr", "create"]:
            return _proc("https://github.com/alice/demo-repo/pull/14\n")
        if bin_name == "agent-gh" and cmd[1:3] == ["pr", "merge"]:
            merge_calls.append(cmd)
            if "--auto" in cmd:
                return _proc(
                    "",
                    "GraphQL: Auto merge is not allowed for this repository (enablePullRequestAutoMerge)",
                    returncode=1,
                )
            return _proc("Merged PR #14\n")
        if bin_name == "agent-gh" and cmd[1:3] == ["issue", "edit"]:
            return _proc("")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["ship", "11", "agent/implementer/t-11-sfx", "--project", str(repo)])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["merged_queued"] is True
    assert len(merge_calls) == 2
    assert "--auto" in merge_calls[0]
    assert "--auto" not in merge_calls[1]
    board = ops._load_board()
    assert board is not None
    assert board.list_active_tickets("alice/demo-repo", agency_dir=agency) == set()


def test_commit_ws_git_fallback_uses_agent_git_without_config_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ops = _load_ops()
    ws_mod = _load_workspace()
    repo = _make_repo(tmp_path)

    created = ws_mod.create_workspace(repo, 171)
    ws_dir = Path(created["ws_dir"])
    (ws_dir / "app.py").write_text("x = 171\n", encoding="utf-8")
    ws_diff = ws_mod.diff_workspace(repo, ws_dir)

    key_path = tmp_path / "agent_sign_ed25519"
    key_path.write_text("PRIVATE\n", encoding="utf-8")
    Path(f"{key_path}.pub").write_text("ssh-ed25519 AAAA\n", encoding="utf-8")
    monkeypatch.setenv("GROUNDHOG_AGENT_SIGN_KEY", str(key_path))

    real_run = subprocess.run
    observed: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if Path(cmd[0]).name == "agent-git":
            observed.append(cmd)
            if cmd[1] == "commit":
                return real_run(
                    [
                        "git",
                        "-c",
                        "user.name=groundhog-agent",
                        "-c",
                        "user.email=agent@groundhog.local",
                        "-c",
                        "commit.gpgsign=false",
                        *cmd[1:],
                    ],
                    **kwargs,  # type: ignore[arg-type]
                )
            if cmd[1] == "push":
                return _proc("")
        return real_run(cmd, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    ops._commit_ws_git_fallback(
        "/usr/local/bin/agent-git",
        repo,
        "alice/demo-repo",
        "agent/implementer/t-171-sign",
        str(ws_diff["base_commit"]),
        "Sign fallback (#171)",
        ws_dir,
        ws_diff,
    )

    assert observed == [
        ["/usr/local/bin/agent-git", "commit", "-q", "-m", "Sign fallback (#171)"],
        ["/usr/local/bin/agent-git", "push", "-u", "origin", "agent/implementer/t-171-sign"],
    ]


@pytest.mark.parametrize("source", ["env", "default_home"])
def test_commit_ws_git_fallback_plain_git_signs_with_agent_ssh_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    ops = _load_ops()
    ws_mod = _load_workspace()
    repo = _make_repo(tmp_path)

    created = ws_mod.create_workspace(repo, 172)
    ws_dir = Path(created["ws_dir"])
    (ws_dir / "app.py").write_text("x = 172\n", encoding="utf-8")
    ws_diff = ws_mod.diff_workspace(repo, ws_dir)

    fake_home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(fake_home))
    if source == "env":
        key_path = tmp_path / "custom_agent_ed25519"
        monkeypatch.setenv("GROUNDHOG_AGENT_SIGN_KEY", str(key_path))
    else:
        monkeypatch.delenv("GROUNDHOG_AGENT_SIGN_KEY", raising=False)
        key_path = fake_home / ".config" / "groundhog" / "agent_sign_ed25519"
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_text("PRIVATE\n", encoding="utf-8")
    Path(f"{key_path}.pub").write_text("ssh-ed25519 AAAA\n", encoding="utf-8")

    real_run = subprocess.run
    commit_cmds: list[list[str]] = []
    push_cmds: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if "commit" in cmd:
            commit_cmds.append(cmd)
            return _proc("")
        if "push" in cmd:
            push_cmds.append(cmd)
            return _proc("")
        return real_run(cmd, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    ops._commit_ws_git_fallback(
        "git",
        repo,
        "alice/demo-repo",
        "agent/implementer/t-172-sign",
        str(ws_diff["base_commit"]),
        "Sign with SSH key (#172)",
        ws_dir,
        ws_diff,
    )

    assert commit_cmds == [
        [
            "git",
            "-c",
            "user.name=groundhog-agent",
            "-c",
            "user.email=agent@groundhog.local",
            "-c",
            "gpg.format=ssh",
            "-c",
            f"user.signingkey={key_path}",
            "-c",
            "commit.gpgsign=true",
            "-c",
            "tag.gpgsign=false",
            "commit",
            "-q",
            "-m",
            "Sign with SSH key (#172)",
        ]
    ]
    assert push_cmds == [["git", "push", "-u", "origin", "agent/implementer/t-172-sign"]]


@pytest.mark.parametrize("case", ["no_key", "missing_pub", "missing_priv", "bad_env"])
def test_commit_ws_git_fallback_plain_git_unsigned_when_key_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    ops = _load_ops()
    ws_mod = _load_workspace()
    repo = _make_repo(tmp_path)

    created = ws_mod.create_workspace(repo, 173)
    ws_dir = Path(created["ws_dir"])
    (ws_dir / "app.py").write_text("x = 173\n", encoding="utf-8")
    ws_diff = ws_mod.diff_workspace(repo, ws_dir)

    fake_home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(fake_home))
    default_key = fake_home / ".config" / "groundhog" / "agent_sign_ed25519"
    monkeypatch.delenv("GROUNDHOG_AGENT_SIGN_KEY", raising=False)

    if case == "missing_pub":
        default_key.parent.mkdir(parents=True, exist_ok=True)
        default_key.write_text("PRIVATE\n", encoding="utf-8")
    elif case == "missing_priv":
        default_key.parent.mkdir(parents=True, exist_ok=True)
        Path(f"{default_key}.pub").write_text("ssh-ed25519 AAAA\n", encoding="utf-8")
    elif case == "bad_env":
        default_key.parent.mkdir(parents=True, exist_ok=True)
        default_key.write_text("PRIVATE\n", encoding="utf-8")
        Path(f"{default_key}.pub").write_text("ssh-ed25519 AAAA\n", encoding="utf-8")
        monkeypatch.setenv("GROUNDHOG_AGENT_SIGN_KEY", str(tmp_path / "missing_key"))

    real_run = subprocess.run
    commit_cmds: list[list[str]] = []
    push_cmds: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if "commit" in cmd:
            commit_cmds.append(cmd)
        if "push" in cmd:
            push_cmds.append(cmd)
            return _proc("")
        return real_run(cmd, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    ops._commit_ws_git_fallback(
        "git",
        repo,
        "alice/demo-repo",
        "agent/implementer/t-173-unsigned",
        str(ws_diff["base_commit"]),
        "Unsigned fallback (#173)",
        ws_dir,
        ws_diff,
    )

    assert commit_cmds == [
        [
            "git",
            "-c",
            "user.name=groundhog-agent",
            "-c",
            "user.email=agent@groundhog.local",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "tag.gpgsign=false",
            "commit",
            "-q",
            "-m",
            "Unsigned fallback (#173)",
        ]
    ]
    assert push_cmds == [["git", "push", "-u", "origin", "agent/implementer/t-173-unsigned"]]


def test_can_use_graphql_commit_allows_binary_and_skips_modes_and_symlinks(tmp_path: Path) -> None:
    ops = _load_ops()
    (tmp_path / "data.bin").write_bytes(b"\x00\xff\x01\x02")
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")

    assert ops._can_use_graphql_commit(
        "/usr/local/bin/agent-gh",
        "alice/demo-repo",
        tmp_path,
        {
            "additions": ["data.bin"],
            "modifications": [],
            "binary_paths": ["data.bin"],
            "changed_files": ["data.bin"],
        },
    )
    assert not ops._can_use_graphql_commit(
        "/usr/local/bin/agent-gh",
        "alice/demo-repo",
        tmp_path,
        {
            "additions": [],
            "modifications": ["app.py"],
            "mode_changes": [{"path": "app.py", "old_mode": "100644", "new_mode": "100755"}],
            "changed_files": ["app.py"],
        },
    )
    assert not ops._can_use_graphql_commit(
        "/usr/local/bin/agent-gh",
        "alice/demo-repo",
        tmp_path,
        {"additions": ["link"], "modifications": [], "symlinks": ["link"], "changed_files": ["link"]},
    )


def test_ship_ws_graphql_commits_binary_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import base64

    ops = _load_ops()
    ws_mod = _load_workspace()
    repo = _make_repo(tmp_path)
    (repo / "existing.bin").write_bytes(b"\x01\x02\x03\x00")
    _git(repo, "add", "existing.bin")
    _git(repo, "commit", "-qm", "add binary")

    created = ws_mod.create_workspace(repo, 188)
    ws_dir = Path(created["ws_dir"])
    (ws_dir / "added.bin").write_bytes(b"\x00\xff\xfe\x89PNG")
    (ws_dir / "existing.bin").write_bytes(b"\x04\x05\x00\xff")

    real_run = subprocess.run
    real_which = shutil.which
    graphql_payloads: list[dict[str, object]] = []

    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: (
            f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh", "groundhog"} else real_which(name)
        ),
    )

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if Path(cmd[0]).name == "git":
            return real_run(cmd, **kwargs)  # type: ignore[arg-type]
        name = Path(cmd[0]).name
        if name == "groundhog":
            return _proc("Repo policies:\n  alice/demo-repo: autonomous\n")
        if name == "agent-gh" and cmd[1:3] == ["issue", "view"]:
            return _proc(json.dumps({"title": "Binary via GraphQL"}))
        if name == "agent-gh" and cmd[1] == "api" and "graphql" not in cmd:
            return _proc(json.dumps({"ref": "refs/heads/agent/implementer/t-188-binary-via-graphql"}))
        if name == "agent-gh" and cmd[1:3] == ["api", "graphql"]:
            raw_in = kwargs.get("input")
            assert isinstance(raw_in, str)
            graphql_payloads.append(json.loads(raw_in))
            return _proc(json.dumps({"data": {"createCommitOnBranch": {"commit": {"oid": "bin123"}}}}))
        if name == "agent-gh" and cmd[1:3] == ["pr", "create"]:
            return _proc("https://github.com/alice/demo-repo/pull/301\n")
        if name == "agent-gh" and cmd[1:3] == ["pr", "merge"]:
            return _proc("")
        if name == "agent-gh" and cmd[1:3] == ["issue", "edit"]:
            return _proc("")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["ship", "--project", str(repo), "188", "--ws", str(ws_dir)])
    assert rc == 0
    assert not ws_dir.exists()
    assert len(graphql_payloads) == 1
    gql_input = graphql_payloads[0]["variables"]["input"]  # type: ignore[index]
    additions = {a["path"]: base64.b64decode(a["contents"]) for a in gql_input["fileChanges"]["additions"]}
    assert additions == {
        "added.bin": b"\x00\xff\xfe\x89PNG",
        "existing.bin": b"\x04\x05\x00\xff",
    }
    out = json.loads(capsys.readouterr().out)
    assert out["commit_method"] == "graphql"


def test_ship_ws_resumes_when_graphql_branch_and_open_pr_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    ws_mod = _load_workspace()
    agency = tmp_path / "agency"
    monkeypatch.setenv("AGENCY_HOME", str(agency))
    repo = _make_repo(tmp_path)

    created = ws_mod.create_workspace(repo, 189)
    ws_dir = Path(created["ws_dir"])
    (ws_dir / "app.py").write_text("x = 189\n", encoding="utf-8")

    real_run = subprocess.run
    real_which = shutil.which
    calls: list[list[str]] = []
    graphql_inputs: list[dict[str, object]] = []

    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: (
            f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh", "groundhog"} else real_which(name)
        ),
    )

    branch = "agent/implementer/t-189-resume-ship"

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if Path(cmd[0]).name == "git":
            return real_run(cmd, **kwargs)  # type: ignore[arg-type]
        calls.append(cmd)
        name = Path(cmd[0]).name
        if name == "groundhog":
            return _proc("Repo policies:\n  alice/demo-repo: autonomous\n")
        if name == "agent-gh" and cmd[1:3] == ["issue", "view"]:
            return _proc(json.dumps({"title": "Resume ship"}))
        if name == "agent-gh" and cmd[1] == "api" and "graphql" not in cmd:
            if "--method" in cmd and "POST" in cmd:
                return _proc("", '{"message":"Reference already exists","status":"422"}', returncode=1)
            if f"repos/alice/demo-repo/git/ref/heads/{branch}" in cmd:
                return _proc(json.dumps({"ref": f"refs/heads/{branch}", "object": {"sha": "prevhead999"}}))
        if name == "agent-gh" and cmd[1:3] == ["api", "graphql"]:
            raw_in = kwargs.get("input")
            assert isinstance(raw_in, str)
            payload = json.loads(raw_in)
            graphql_inputs.append(payload["variables"]["input"])
            return _proc(json.dumps({"data": {"createCommitOnBranch": {"commit": {"oid": "newhead111"}}}}))
        if name == "agent-gh" and cmd[1:3] == ["pr", "create"]:
            return _proc(
                "",
                f'a pull request for branch "{branch}" into branch "main" already exists:\nhttps://github.com/alice/demo-repo/pull/302',
                returncode=1,
            )
        if name == "agent-gh" and cmd[1:3] == ["pr", "list"]:
            return _proc(
                json.dumps(
                    [
                        {
                            "number": 302,
                            "url": "https://github.com/alice/demo-repo/pull/302",
                            "headRefName": branch,
                        }
                    ]
                )
            )
        if name == "agent-gh" and cmd[1:3] == ["pr", "merge"]:
            return _proc("")
        if name == "agent-gh" and cmd[1:3] == ["issue", "edit"]:
            return _proc("")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["ship", "--project", str(repo), "189", "--ws", str(ws_dir)])
    assert rc == 0
    assert not ws_dir.exists()
    assert len(graphql_inputs) == 1
    assert graphql_inputs[0]["expectedHeadOid"] == "prevhead999"
    assert any(Path(c[0]).name == "agent-gh" and c[1:3] == ["pr", "merge"] and "302" in c for c in calls)
    assert any(Path(c[0]).name == "agent-gh" and c[1:3] == ["issue", "edit"] and "189" in c for c in calls)
    out = json.loads(capsys.readouterr().out)
    assert out["pr_url"] == "https://github.com/alice/demo-repo/pull/302"
    assert out["pr_ref"] == "302"
    assert out["merged_queued"] is True
    assert out["ws_cleaned"] is True
    board = ops._load_board()
    assert board is not None
    assert board.list_active_tickets("alice/demo-repo", agency_dir=agency) == {189}


@pytest.mark.parametrize("remote_state", ["up_to_date", "updated"])
def test_ship_ws_resumes_git_fallback_when_remote_branch_and_pr_exist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    remote_state: str,
) -> None:
    ops = _load_ops()
    ws_mod = _load_workspace()
    repo = _make_repo(tmp_path)

    # Create a bare remote repo holding an existing interrupted push on the branch.
    remote_repo = tmp_path / "remote.git"
    _git(tmp_path, "clone", "--bare", str(repo), str(remote_repo))
    seed_repo = tmp_path / "seed"
    _git(tmp_path, "clone", str(remote_repo), str(seed_repo))
    branch = "agent/implementer/t-190-resume-fallback"
    _git(seed_repo, "switch", "-qc", branch, "main")
    (seed_repo / "app.py").write_text("x = 190\n", encoding="utf-8")
    os.chmod(seed_repo / "app.py", 0o755)
    _git(seed_repo, "commit", "-qam", "previous interrupted push")
    _git(seed_repo, "push", "-u", "origin", branch)

    created = ws_mod.create_workspace(repo, 190)
    ws_dir = Path(created["ws_dir"])
    (ws_dir / "app.py").write_text(
        "x = 190\n" if remote_state == "up_to_date" else "x = 191\n", encoding="utf-8"
    )
    os.chmod(ws_dir / "app.py", 0o755)

    real_run = subprocess.run
    real_which = shutil.which
    push_calls: list[list[str]] = []
    fetch_calls: list[list[str]] = []

    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: (
            f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh", "groundhog"} else real_which(name)
        ),
    )

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        name = Path(cmd[0]).name
        if name == "git":
            # Redirect remote URL overrides in _commit_ws_git_fallback to our local bare remote.
            if cmd[1:4] == ["remote", "set-url", "origin"]:
                return real_run(["git", "remote", "set-url", "origin", str(remote_repo)], **kwargs)  # type: ignore[arg-type]
            return real_run(cmd, **kwargs)  # type: ignore[arg-type]
        if name == "groundhog":
            return _proc("Repo policies:\n  alice/demo-repo: human-review\n")
        if name == "agent-gh" and cmd[1:3] == ["issue", "view"]:
            return _proc(json.dumps({"title": "Resume fallback"}))
        if name == "agent-git" and cmd[1] == "commit":
            return real_run(
                [
                    "git",
                    "-c",
                    "user.name=groundhog-agent",
                    "-c",
                    "user.email=agent@groundhog.local",
                    "-c",
                    "commit.gpgsign=false",
                    *cmd[1:],
                ],
                **kwargs,  # type: ignore[arg-type]
            )
        if name == "agent-git" and cmd[1] == "push":
            push_calls.append(cmd)
            return real_run(["git", *cmd[1:]], **kwargs)  # type: ignore[arg-type]
        if name == "agent-git" and cmd[1] == "fetch":
            fetch_calls.append(cmd)
            return real_run(["git", *cmd[1:]], **kwargs)  # type: ignore[arg-type]
        if name == "agent-gh" and cmd[1:3] == ["pr", "create"]:
            return _proc(
                "",
                f'a pull request for branch "{branch}" into branch "main" already exists',
                returncode=1,
            )
        if name == "agent-gh" and cmd[1:3] == ["pr", "list"]:
            return _proc(
                json.dumps(
                    [
                        {
                            "number": 303,
                            "url": "https://github.com/alice/demo-repo/pull/303",
                            "headRefName": branch,
                        }
                    ]
                )
            )
        if name == "agent-gh" and cmd[1:3] == ["issue", "edit"]:
            return _proc("")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["ship", "--project", str(repo), "190", "--ws", str(ws_dir)])
    assert rc == 0
    assert not ws_dir.exists()
    assert len(fetch_calls) == 1
    if remote_state == "up_to_date":
        # Initial push rejected, fetch sees identical tree -> no second push.
        assert len(push_calls) == 1
    else:
        # Initial push rejected -> fetch + reset --soft FETCH_HEAD + recommit -> fast-forward push succeeds.
        assert len(push_calls) == 2
        show_proc = real_run(
            ["git", "--git-dir", str(remote_repo), "show", f"refs/heads/{branch}:app.py"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert show_proc.stdout == "x = 191\n"

    out = json.loads(capsys.readouterr().out)
    assert out["commit_method"] == "git-fallback"
    assert out["pr_url"] == "https://github.com/alice/demo-repo/pull/303"
    assert out["pr_ref"] == "303"
    assert out["ws_cleaned"] is True
