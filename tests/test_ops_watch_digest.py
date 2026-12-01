"""Tests for ops.py watch and digest subcommands."""

from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timedelta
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


def _proc(stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


def _write_verdicts(project: Path, rows: list[dict[str, object]]) -> None:
    agency = project / ".agency"
    agency.mkdir(parents=True, exist_ok=True)
    with (agency / "verdicts.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["recorded_at", "ticket", "attempt", "result", "reason"])
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _write_ledger(project: Path, rows: list[dict[str, object]]) -> None:
    agency = project / ".agency"
    agency.mkdir(parents=True, exist_ok=True)
    with (agency / "ledger.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["ended_at", "session", "chain", "ticket", "usd"])
        writer.writeheader()
        for idx, row in enumerate(rows):
            writer.writerow({"session": f"s-{idx}", "chain": "c-0", **row})


def test_watch_never_invokes_git_pull_and_classifies_prs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    calls: list[list[str]] = []

    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh"} else None,
    )

    prs = [
        {
            "number": 101,
            "title": "Merged PR",
            "headRefName": "agent/implementer/t-11-done",
            "body": "Closes #11",
            "state": "MERGED",
            "mergedAt": "2026-12-01T08:00:00Z",
            "isDraft": False,
            "statusCheckRollup": [{"name": "verify", "conclusion": "SUCCESS"}],
        },
        {
            "number": 102,
            "title": "Passing PR",
            "headRefName": "agent/implementer/t-12-ok",
            "body": "Closes #12",
            "state": "OPEN",
            "mergedAt": None,
            "isDraft": False,
            "statusCheckRollup": [
                {"name": "verify", "status": "COMPLETED", "conclusion": "SUCCESS"},
                {"name": "lint", "status": "COMPLETED", "conclusion": "NEUTRAL"},
            ],
        },
        {
            "number": 103,
            "title": "Running PR",
            "headRefName": "agent/implementer/t-13-wait",
            "body": "Closes #13",
            "state": "OPEN",
            "mergedAt": None,
            "isDraft": False,
            "statusCheckRollup": [{"name": "verify", "status": "IN_PROGRESS", "conclusion": None}],
        },
        {
            "number": 104,
            "title": "Queued PR",
            "headRefName": "agent/implementer/t-14-queued",
            "body": "Closes #14",
            "state": "OPEN",
            "mergedAt": None,
            "isDraft": False,
            "statusCheckRollup": [],
        },
        {
            "number": 105,
            "title": "Status pending PR",
            "headRefName": "agent/implementer/t-15-ctx",
            "body": "Closes #15",
            "state": "OPEN",
            "mergedAt": None,
            "isDraft": False,
            "statusCheckRollup": [{"context": "ci/build", "state": "PENDING"}],
        },
        {
            "number": 106,
            "title": "Broken PR",
            "headRefName": "agent/implementer/t-16-fail",
            "body": "Closes #16",
            "state": "OPEN",
            "mergedAt": None,
            "isDraft": False,
            "statusCheckRollup": [
                {"name": "verify", "status": "COMPLETED", "conclusion": "FAILURE"},
                {"name": "other", "status": "IN_PROGRESS", "conclusion": None},
            ],
        },
    ]

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        bin_name = Path(cmd[0]).name
        assert bin_name == "agent-gh", f"unexpected binary invoked: {cmd}"
        assert "pull" not in cmd
        if cmd[1:3] == ["pr", "list"]:
            return _proc(json.dumps(prs))
        if cmd[1:3] == ["issue", "view"]:
            return _proc(json.dumps({"labels": [{"name": "in-progress"}]}))
        if cmd[1:3] == ["issue", "edit"]:
            return _proc("")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["watch", "--project", str(tmp_path)])
    assert rc == 0

    raw = capsys.readouterr().out.strip()
    assert "\n" not in raw
    out = json.loads(raw)

    assert out["checked"] == 6
    assert [item["pr"] for item in out["merged"]] == [101]
    assert [item["pr"] for item in out["passing"]] == [102]
    assert [item["pr"] for item in out["pending"]] == [103, 104, 105]
    assert [item["pr"] for item in out["failed"]] == [106]
    assert out["failed"][0]["ticket"] == 16
    assert out["needs_attention"] is True
    assert not any("git" in Path(c[0]).name or "pull" in c for c in calls)


def test_watch_idempotent_needs_human_labelling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    edit_calls: list[list[str]] = []

    monkeypatch.setattr(
        ops.shutil, "which", lambda name: "/usr/local/bin/agent-gh" if name == "agent-gh" else None
    )

    prs = [
        {
            "number": 201,
            "title": "Fail without label",
            "headRefName": "agent/implementer/t-17-a",
            "body": "Closes #17",
            "state": "OPEN",
            "mergedAt": None,
            "statusCheckRollup": [{"name": "verify", "conclusion": "FAILURE"}],
        },
        {
            "number": 202,
            "title": "Fail already labelled",
            "headRefName": "agent/implementer/t-18-b",
            "body": "Closes #18",
            "state": "OPEN",
            "mergedAt": None,
            "statusCheckRollup": [{"context": "ci", "state": "ERROR"}],
        },
        {
            "number": 203,
            "title": "Duplicate ticket failure",
            "headRefName": "agent/implementer/t-17-a-retry",
            "body": "Closes #17",
            "state": "OPEN",
            "mergedAt": None,
            "statusCheckRollup": [{"name": "verify", "conclusion": "TIMED_OUT"}],
        },
    ]

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd[1:3] == ["pr", "list"]:
            return _proc(json.dumps(prs))
        if cmd[1:3] == ["issue", "view"]:
            ticket = cmd[3]
            if ticket == "17":
                return _proc(json.dumps({"labels": [{"name": "in-progress"}]}))
            if ticket == "18":
                return _proc(json.dumps({"labels": [{"name": "in-progress"}, {"name": "needs-human"}]}))
        if cmd[1:3] == ["issue", "edit"]:
            edit_calls.append(cmd)
            return _proc("")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["watch", "--project", str(tmp_path)])
    assert rc == 0

    out = json.loads(capsys.readouterr().out)
    assert out["needs_attention"] is True
    assert len(out["failed"]) == 3
    assert len(edit_calls) == 1
    assert edit_calls[0][-1] == "17"
    assert "--add-label" in edit_calls[0] and "needs-human" in edit_calls[0]


def test_watch_all_clear_sets_needs_attention_false(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    monkeypatch.setattr(
        ops.shutil, "which", lambda name: "/usr/local/bin/agent-gh" if name == "agent-gh" else None
    )

    prs = [
        {
            "number": 301,
            "title": "Clean PR",
            "headRefName": "agent/implementer/t-30-clean",
            "body": "Closes #30",
            "state": "OPEN",
            "mergedAt": None,
            "statusCheckRollup": [{"name": "verify", "conclusion": "SUCCESS"}],
        }
    ]

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd[1:3] == ["pr", "list"]:
            return _proc(json.dumps(prs))
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["watch", "--project", str(tmp_path)])
    assert rc == 0

    out = json.loads(capsys.readouterr().out)
    assert out == {
        "checked": 1,
        "merged": [],
        "passing": [{"pr": 301, "ticket": 30, "title": "Clean PR"}],
        "pending": [],
        "failed": [],
        "needs_attention": False,
    }


def test_watch_prs_filtering(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    viewed: list[str] = []
    monkeypatch.setattr(
        ops.shutil, "which", lambda name: "/usr/local/bin/agent-gh" if name == "agent-gh" else None
    )

    pr_map = {
        "55": {
            "number": 55,
            "title": "Merged feature",
            "headRefName": "agent/implementer/t-5-feat",
            "body": "Closes #5",
            "state": "MERGED",
            "mergedAt": "2026-12-01T07:00:00Z",
            "statusCheckRollup": [],
        },
        "56": {
            "number": 56,
            "title": "Passing feature",
            "headRefName": "agent/implementer/t-6-feat",
            "body": "Closes #6",
            "state": "OPEN",
            "mergedAt": None,
            "statusCheckRollup": [{"name": "verify", "conclusion": "SUCCESS"}],
        },
    }

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        assert cmd[1:3] == ["pr", "view"]
        num = cmd[3]
        viewed.append(num)
        return _proc(json.dumps(pr_map[num]))

    monkeypatch.setattr(ops.subprocess, "run", fake_run)
    rc = ops.main(["watch", "--project", str(tmp_path), "--prs", "#55, 56"])
    assert rc == 0
    assert viewed == ["55", "56"]

    out = json.loads(capsys.readouterr().out)
    assert out["checked"] == 2
    assert [item["pr"] for item in out["merged"]] == [55]
    assert [item["pr"] for item in out["passing"]] == [56]
    assert out["needs_attention"] is False


def test_watch_invalid_prs_returns_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    monkeypatch.setattr(
        ops.shutil, "which", lambda name: "/usr/local/bin/agent-gh" if name == "agent-gh" else None
    )
    rc = ops.main(["watch", "--project", str(tmp_path), "--prs", "abc"])
    assert rc != 0
    assert "invalid" in capsys.readouterr().err


def _mock_digest_gh(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    if cmd[1:3] == ["issue", "list"]:
        label = cmd[cmd.index("--label") + 1]
        by_label = {
            "ready-for-agent": [{"number": 1, "title": "R1"}, {"number": 2, "title": "R2"}],
            "in-progress": [{"number": 3, "title": "P1"}],
            "needs-human": [
                {"number": 4, "title": "H1"},
                {"number": 5, "title": "H2"},
                {"number": 6, "title": "H3"},
            ],
        }
        return _proc(json.dumps(by_label[label]))
    if cmd[1:3] == ["pr", "list"]:
        return _proc(
            json.dumps(
                [
                    {
                        "number": 70,
                        "title": "Passing PR",
                        "headRefName": "agent/implementer/t-3-p1",
                        "body": "Closes #3",
                        "state": "OPEN",
                        "mergedAt": None,
                        "isDraft": False,
                        "statusCheckRollup": [{"name": "verify", "conclusion": "SUCCESS"}],
                    },
                    {
                        "number": 71,
                        "title": "Failing PR",
                        "headRefName": "agent/implementer/t-4-h1",
                        "body": "Closes #4",
                        "state": "OPEN",
                        "mergedAt": None,
                        "isDraft": True,
                        "statusCheckRollup": [{"name": "verify", "conclusion": "FAILURE"}],
                    },
                ]
            )
        )
    raise AssertionError(f"unexpected command: {cmd}")


def test_digest_json_combines_verdicts_issues_and_prs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    monkeypatch.setattr(
        ops.shutil, "which", lambda name: "/usr/local/bin/agent-gh" if name == "agent-gh" else None
    )
    monkeypatch.setattr(ops.subprocess, "run", _mock_digest_gh)

    now = datetime.now()
    recent = (now - timedelta(days=1)).isoformat(timespec="seconds")
    old = (now - timedelta(days=30)).isoformat(timespec="seconds")
    _write_verdicts(
        tmp_path,
        [
            {"recorded_at": recent, "ticket": "10", "attempt": "1", "result": "PASS", "reason": "ok"},
            {"recorded_at": recent, "ticket": "11", "attempt": "1", "result": "FAIL", "reason": "lint"},
            {"recorded_at": recent, "ticket": "11", "attempt": "2", "result": "PASS", "reason": "fixed"},
            {"recorded_at": recent, "ticket": "12", "attempt": "1", "result": "FAIL", "reason": "test"},
            {"recorded_at": recent, "ticket": "12", "attempt": "2", "result": "FAIL", "reason": "still bad"},
            {"recorded_at": old, "ticket": "9", "attempt": "1", "result": "PASS", "reason": "stale"},
        ],
    )
    _write_ledger(
        tmp_path,
        [
            {"ended_at": recent, "ticket": "10", "usd": "0.10"},
            {"ended_at": recent, "ticket": "11", "usd": "0.20"},
            {"ended_at": old, "ticket": "9", "usd": "5.00"},
        ],
    )

    rc = ops.main(["digest", "--project", str(tmp_path), "--days", "7", "--format", "json"])
    assert rc == 0

    raw = capsys.readouterr().out.strip()
    assert "\n" not in raw
    out = json.loads(raw)

    assert out["days"] == 7
    assert out["verdicts"] == {
        "tickets_reviewed": 3,
        "first_pass": 1,
        "retry_pass": 1,
        "escalated": 1,
        "first_pass_rate": 0.333,
        "passed_tickets": 2,
        "avg_usd_per_ticket": 0.15,
    }
    assert out["issues"] == {
        "ready_for_agent": 2,
        "in_progress": 1,
        "needs_human": 3,
    }
    assert out["prs"]["open_count"] == 2
    assert out["prs"]["passing"] == 1
    assert out["prs"]["pending"] == 0
    assert out["prs"]["failed"] == 1
    assert out["prs"]["draft"] == 1
    assert [item["pr"] for item in out["prs"]["items"]] == [70, 71]


def test_digest_days_zero_includes_all_verdicts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    monkeypatch.setattr(
        ops.shutil, "which", lambda name: "/usr/local/bin/agent-gh" if name == "agent-gh" else None
    )
    monkeypatch.setattr(ops.subprocess, "run", _mock_digest_gh)

    now = datetime.now()
    recent = (now - timedelta(days=1)).isoformat(timespec="seconds")
    old = (now - timedelta(days=30)).isoformat(timespec="seconds")
    _write_verdicts(
        tmp_path,
        [
            {"recorded_at": recent, "ticket": "10", "attempt": "1", "result": "PASS", "reason": "ok"},
            {"recorded_at": old, "ticket": "9", "attempt": "1", "result": "PASS", "reason": "old"},
        ],
    )

    rc = ops.main(["digest", "--project", str(tmp_path), "--days", "0", "--format", "json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["days"] == 0
    assert out["verdicts"]["tickets_reviewed"] == 2
    assert out["verdicts"]["first_pass_rate"] == 1.0


def test_digest_markdown_format(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    monkeypatch.setattr(
        ops.shutil, "which", lambda name: "/usr/local/bin/agent-gh" if name == "agent-gh" else None
    )
    monkeypatch.setattr(ops.subprocess, "run", _mock_digest_gh)

    recent = datetime.now().isoformat(timespec="seconds")
    _write_verdicts(
        tmp_path,
        [
            {"recorded_at": recent, "ticket": "10", "attempt": "1", "result": "PASS", "reason": "ok"},
            {"recorded_at": recent, "ticket": "11", "attempt": "1", "result": "FAIL", "reason": "lint"},
            {"recorded_at": recent, "ticket": "11", "attempt": "2", "result": "PASS", "reason": "ok"},
        ],
    )

    rc = ops.main(["digest", "--project", str(tmp_path), "--days", "7", "--format", "markdown"])
    assert rc == 0
    md = capsys.readouterr().out
    assert "# Agency Digest (last 7 days)" in md
    assert "50%" in md
    assert "Retries passed: 1" in md
    assert "Escalations: 0" in md
    assert "ready-for-agent: 2" in md
    assert "in-progress: 1" in md
    assert "needs-human: 3" in md
    assert "#70" in md and "#71" in md
    assert "[failed]" in md and "[passing]" in md


def test_digest_empty_verdicts_json_and_markdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    monkeypatch.setattr(
        ops.shutil, "which", lambda name: "/usr/local/bin/agent-gh" if name == "agent-gh" else None
    )

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd[1:3] in (["issue", "list"], ["pr", "list"]):
            return _proc("[]")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)

    rc_json = ops.main(["digest", "--project", str(tmp_path), "--format", "json"])
    assert rc_json == 0
    out = json.loads(capsys.readouterr().out)
    assert out["verdicts"] == {
        "tickets_reviewed": 0,
        "first_pass": 0,
        "retry_pass": 0,
        "escalated": 0,
        "first_pass_rate": None,
        "passed_tickets": 0,
        "avg_usd_per_ticket": None,
    }
    assert out["issues"] == {"ready_for_agent": 0, "in_progress": 0, "needs_human": 0}
    assert out["prs"]["open_count"] == 0

    rc_md = ops.main(["digest", "--project", str(tmp_path), "--format", "markdown"])
    assert rc_md == 0
    md = capsys.readouterr().out
    assert "Tickets reviewed: 0" in md
    assert "First-pass rate: n/a" in md
    assert "Open Agent-Authored PRs (0)" in md
