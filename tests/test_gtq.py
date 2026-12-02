"""Tests for the slimmed groundhog-agency verdict & metrics CLI (harness/.claude/hooks/gtq.py)."""

from __future__ import annotations

import ast
import csv
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

GTQ_PATH = Path(__file__).resolve().parents[1] / "harness" / ".claude" / "hooks" / "gtq.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gtq", GTQ_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["gtq"] = mod
    spec.loader.exec_module(mod)
    return mod


gtq = _load()

T0 = "2026-11-18T00:00:00.000Z"


# ------------------------------------------------------------------ slimming & compatibility


def test_gtq_is_slim_and_legacy_subcommands_removed() -> None:
    src = GTQ_PATH.read_text(encoding="utf-8")
    lines = src.splitlines()
    assert len(lines) <= 350, f"gtq.py should be <= 350 lines, got {len(lines)}"
    for forbidden in (
        "PRICES",
        "LONG_PROMPT_PRICES",
        "PROJECTS_DIR",
        "cmd_report",
        "cmd_guard",
        "cmd_brief",
        "cmd_statusline",
        "cmd_ledger",
        "cmd_pretool",
        "cmd_posttool",
        "pause_state",
    ):
        assert not hasattr(gtq, forbidden), f"legacy symbol {forbidden} still present in gtq.py"
    for removed_cmd in ("report", "guard", "brief", "statusline", "ledger", "pretool", "posttool"):
        with pytest.raises(SystemExit) as exc:
            gtq.main([removed_cmd])
        assert exc.value.code == 2


def test_gtq_py312_ruff_and_py39_compat() -> None:
    src = GTQ_PATH.read_text(encoding="utf-8")
    ast.parse(src, filename=str(GTQ_PATH), feature_version=(3, 9))

    sibling_ruff = Path(sys.executable).with_name("ruff")
    ruff = str(sibling_ruff) if sibling_ruff.is_file() else shutil.which("ruff")
    assert ruff is not None, "ruff executable must be available"
    proc = subprocess.run(
        [
            ruff,
            "check",
            "--no-cache",
            "--isolated",
            "--target-version",
            "py312",
            "--line-length",
            "110",
            "--select",
            "E,F,I,UP,B,SIM,RUF",
            str(GTQ_PATH),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"ruff py312 failed:\n{proc.stdout}\n{proc.stderr}"


# ------------------------------------------------------------------ helpers


@pytest.mark.parametrize(
    ("branch", "ticket"),
    [
        ("t-42-fix-cache", "42"),
        ("agent/t-107-login", "107"),
        ("agent/implementer/t-153-extract", "153"),
        ("main", ""),
        ("feat-42", ""),
    ],
)
def test_ticket_of(branch: str, ticket: str) -> None:
    assert gtq.ticket_of(branch) == ticket


@pytest.mark.parametrize(
    ("raw", "safe"),
    [
        ("=1+1", "'=1+1"),
        ("+cmd", "'+cmd"),
        ("-x", "'-x"),
        ("@SUM(A1)", "'@SUM(A1)"),
        ("t-1-ok", "t-1-ok"),
        (42, 42),
    ],
)
def test_csv_safe(raw: object, safe: object) -> None:
    assert gtq.csv_safe(raw) == safe


def test_agency_dir_refuses_symlink(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    target.mkdir()
    (tmp_path / ".agency").symlink_to(target)
    assert gtq.agency_dir(tmp_path) is None
    assert gtq.existing_agency_dir(tmp_path) is None


def test_agency_root_resolves_worktree_and_falls_back_in_non_git(tmp_path: Path) -> None:
    env = os.environ | {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    primary = tmp_path / "primary"
    primary.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=primary, check=True, env=env)
    (primary / "f.txt").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=primary, check=True, env=env)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=primary, check=True, env=env)
    wt = tmp_path / "linked-wt"
    subprocess.run(
        ["git", "worktree", "add", "-q", "-b", "t-109-gtq", str(wt)], cwd=primary, check=True, env=env
    )

    assert gtq.agency_root(wt) == primary.resolve()
    d = gtq.agency_dir(wt)
    assert d == (primary / ".agency").resolve()
    assert not (wt / ".agency").exists()

    plain = tmp_path / "plain"
    plain.mkdir()
    assert gtq.agency_root(plain) == plain
    assert gtq.agency_dir(plain) == (plain / ".agency").resolve()


# ------------------------------------------------------------------ verdicts & metrics


def test_append_verdict_inserts_missing_trailing_newline(tmp_path: Path) -> None:
    agency = tmp_path / ".agency"
    agency.mkdir(mode=0o700)
    verdicts = agency / "verdicts.csv"
    header = ",".join(gtq.VERDICT_FIELDS)
    verdicts.write_text(f"{header}\n2026-11-18T00:00:00,41,1,FAIL,missing test", encoding="utf-8")

    assert gtq.append_verdict(tmp_path, ticket="#42", attempt=1, result="PASS", reason="ok") == verdicts
    assert gtq.append_verdict(tmp_path, ticket="#43", attempt=2, result="FAIL", reason="retry") == verdicts

    with verdicts.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert [(r["ticket"], r["attempt"], r["result"], r["reason"]) for r in rows] == [
        ("41", "1", "FAIL", "missing test"),
        ("42", "1", "PASS", "ok"),
        ("43", "2", "FAIL", "retry"),
    ]
    assert [(r["ticket"], r["attempt"], r["result"], r["reason"]) for r in gtq.read_verdicts(tmp_path)] == [
        ("41", "1", "FAIL", "missing test"),
        ("42", "1", "PASS", "ok"),
        ("43", "2", "FAIL", "retry"),
    ]
    assert b"\r\n\r\n" not in verdicts.read_bytes()
    assert b"\n\n" not in verdicts.read_bytes()

    lf_proj = tmp_path / "lf_proj"
    lf_agency = lf_proj / ".agency"
    lf_agency.mkdir(parents=True, mode=0o700)
    lf_verdicts = lf_agency / "verdicts.csv"
    lf_verdicts.write_text(f"{header}\n2026-11-18T00:00:00,50,1,FAIL,prior\n", encoding="utf-8")
    assert gtq.main(["verdict", "--project", str(lf_proj), "--ticket", "51", "--result", "PASS"]) == 0
    assert [(r["ticket"], r["result"]) for r in gtq.read_verdicts(lf_proj)] == [
        ("50", "FAIL"),
        ("51", "PASS"),
    ]
    assert b"\n\n" not in lf_verdicts.read_bytes()
    assert b"\r\n\r\n" not in lf_verdicts.read_bytes()


def test_metrics_computes_first_pass_retry_and_escalated(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert gtq.append_verdict(tmp_path, ticket="1", attempt=1, result="PASS", reason="clean") is not None
    assert gtq.append_verdict(tmp_path, ticket="2", attempt=1, result="FAIL", reason="lint") is not None
    assert gtq.append_verdict(tmp_path, ticket="2", attempt=2, result="PASS", reason="fixed") is not None
    assert gtq.append_verdict(tmp_path, ticket="3", attempt=1, result="FAIL", reason="broken") is not None
    assert gtq.append_verdict(tmp_path, ticket="3", attempt=2, result="FAIL", reason="escalated") is not None

    assert gtq.main(["metrics", "--project", str(tmp_path), "--json"]) == 0
    m = json.loads(capsys.readouterr().out)
    assert m["tickets_reviewed"] == 3
    assert m["first_pass"] == 1
    assert m["retry_pass"] == 1
    assert m["escalated"] == 1
    assert m["passed_tickets"] == 2
    assert m["first_pass_rate"] == pytest.approx(0.333)


def test_metrics_reports_hook_savings_from_events_jsonl_and_skips_malformed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Missing events.jsonl -> no hook_savings key, no error.
    m_empty = gtq.compute_metrics(tmp_path)
    assert "hook_savings" not in m_empty

    agency = tmp_path / ".agency"
    agency.mkdir(mode=0o700)
    events = agency / "events.jsonl"
    events.write_text(
        "\n".join(
            [
                json.dumps({"ts": T0, "event": "read_dedup_block", "path": "a.py"}),
                "not-valid-json{{{",
                json.dumps(["a", "list", "not", "dict"]),
                json.dumps({"ts": T0, "event": "read_dedup_block", "path": "b.py"}),
                json.dumps({"ts": T0, "event": "read_limit_block", "path": "big.py", "lines": 400}),
                json.dumps(
                    {
                        "ts": T0,
                        "event": "trim_saved",
                        "raw_chars": 5000,
                        "trimmed_chars": 800,
                        "saved_chars": 4200,
                        "cmd": "pytest -q",
                    }
                ),
                json.dumps(
                    {
                        "ts": T0,
                        "event": "trim_saved",
                        "raw_chars": 2000,
                        "trimmed_chars": 1200,
                        "saved_chars": 800,
                        "cmd": "git diff",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # Works even when no verdicts exist yet.
    assert gtq.main(["metrics", "--project", str(tmp_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["hook_savings"] == {
        "events": {"read_dedup_block": 2, "read_limit_block": 1, "trim_saved": 2},
        "total_events": 5,
        "saved_chars": 5000,
    }

    assert gtq.main(["metrics", "--project", str(tmp_path)]) == 0
    text_no_verdicts = capsys.readouterr().out
    assert "Hook savings:" in text_no_verdicts
    assert "read_dedup_block=2" in text_no_verdicts
    assert "read_limit_block=1" in text_no_verdicts
    assert "trim_saved=2" in text_no_verdicts
    assert "saved_chars=5000" in text_no_verdicts

    # Also works when verdicts are present.
    assert gtq.append_verdict(tmp_path, ticket="#109", attempt=1, result="PASS", reason="ok") is not None
    assert gtq.main(["metrics", "--project", str(tmp_path)]) == 0
    text_with_verdicts = capsys.readouterr().out
    assert "Tickets reviewed:" in text_with_verdicts
    assert "Hook savings:" in text_with_verdicts
    assert "saved_chars=5000" in text_with_verdicts
