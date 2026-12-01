"""Tests for the cached AST/regex repo mapper and ticket packer (repomap.py)."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

REPOMAP_PATH = Path(__file__).resolve().parents[1] / "harness" / ".claude" / "hooks" / "repomap.py"


def _load_repomap() -> ModuleType:
    spec = importlib.util.spec_from_file_location("repomap", REPOMAP_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["repomap"] = mod
    spec.loader.exec_module(mod)
    return mod


def _git(repo: Path, *args: str) -> str:
    env = os.environ | {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    res = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    return res.stdout.strip()


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "src").mkdir()
    (repo / "tests").mkdir()
    (repo / "src" / "alpha.py").write_text(
        (
            "class Alpha:\n"
            "    def run(self) -> int:\n"
            "        return 1\n\n"
            "def helper() -> str:\n"
            "    return 'ok'\n"
        ),
        encoding="utf-8",
    )
    (repo / "tests" / "test_alpha.py").write_text(
        "def test_alpha_run() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "initial")
    return repo


def test_repomap_parses_on_python39() -> None:
    src = REPOMAP_PATH.read_text(encoding="utf-8")
    ast.parse(src, filename=str(REPOMAP_PATH), feature_version=(3, 9))


def test_outline_python_ast(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repomap = _load_repomap()
    py_file = tmp_path / "sample.py"
    py_file.write_text(
        "\n".join(
            [
                "class Widget:",
                "    def render(self) -> str:",
                "        def inner() -> str:",
                "            return 'x'",
                "        return inner()",
                "",
                "    async def fetch(self) -> None:",
                "        pass",
                "",
                "def top_level(x: int) -> int:",
                "    return x + 1",
                "",
            ]
        ),
        encoding="utf-8",
    )
    assert repomap.main(["outline", str(py_file)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == [
        "Widget:1-8",
        "Widget.render:2-5",
        "Widget.render.inner:3-4",
        "Widget.fetch:7-8",
        "top_level:10-11",
    ]


def test_outline_python_syntax_error_returns_empty(tmp_path: Path) -> None:
    repomap = _load_repomap()
    bad = tmp_path / "broken.py"
    bad.write_text("def broken(:\n    pass\n", encoding="utf-8")
    assert repomap.extract_outline(bad) == []


@pytest.mark.parametrize(
    ("ext", "content", "expected"),
    [
        (
            ".ts",
            "\n".join(
                [
                    "export interface Config {",
                    "  port: number;",
                    "}",
                    "export type Mode = 'fast' | 'safe';",
                    "export class Server {",
                    "  async handle(req: Request): Promise<void> {",
                    "    if (req) { return; }",
                    "  }",
                    "}",
                    "export const boot = async (cfg: Config): Promise<void> => {",
                    "  console.log(cfg.port);",
                    "};",
                ]
            ),
            ["Config:1-3", "Mode:4-4", "Server:5-9", "Server.handle:6-8", "boot:10-12"],
        ),
        (
            ".tsx",
            "\n".join(
                [
                    "export function Panel() {",
                    "  return <div>ok</div>;",
                    "}",
                    "const Badge = () => {",
                    "  return <span>hi</span>;",
                    "};",
                ]
            ),
            ["Panel:1-3", "Badge:4-6"],
        ),
        (
            ".js",
            "\n".join(
                [
                    "class Store {",
                    "  get(k) {",
                    "    return k;",
                    "  }",
                    "}",
                    "function init() {",
                    "  return new Store();",
                    "}",
                ]
            ),
            ["Store:1-5", "Store.get:2-4", "init:6-8"],
        ),
        (
            ".jsx",
            "\n".join(
                [
                    "export default function App() {",
                    "  return <main />;",
                    "}",
                ]
            ),
            ["App:1-3"],
        ),
        (
            ".go",
            "\n".join(
                [
                    "package main",
                    "",
                    "type Handler struct {",
                    "    name string",
                    "}",
                    "",
                    "func (h *Handler) Serve() {",
                    "    println(h.name)",
                    "}",
                    "",
                    "func main() {",
                    '    println("hi")',
                    "}",
                ]
            ),
            ["Handler:3-5", "Handler.Serve:7-9", "main:11-13"],
        ),
        (
            ".rs",
            "\n".join(
                [
                    "pub mod net {",
                    "    pub struct Client {",
                    "        id: u32,",
                    "    }",
                    "}",
                    "",
                    "pub trait Runner {",
                    "    fn run(&self);",
                    "}",
                    "",
                    "impl Runner for Client {",
                    "    fn run(&self) {",
                    '        println!("ok");',
                    "    }",
                    "}",
                    "",
                    "pub async fn start() {",
                    '    println!("start");',
                    "}",
                ]
            ),
            [
                "net:1-5",
                "Client:2-4",
                "Runner:7-9",
                "impl Runner for Client:11-15",
                "impl Runner for Client.run:12-14",
                "start:17-19",
            ],
        ),
        (
            ".md",
            "\n".join(
                [
                    "# Overview",
                    "Intro text.",
                    "```bash",
                    "# Not a heading inside code fence",
                    "echo hi",
                    "```",
                    "## Architecture",
                    "Details.",
                    "### Cache",
                    "SHA keyed.",
                    "## Usage",
                    "Run it.",
                ]
            ),
            [
                "Overview:1-12",
                "Architecture:7-10",
                "Cache:9-10",
                "Usage:11-12",
            ],
        ),
    ],
)
def test_outline_regex_languages(
    tmp_path: Path,
    ext: str,
    content: str,
    expected: list[str],
) -> None:
    repomap = _load_repomap()
    target = tmp_path / f"sample{ext}"
    target.write_text(content + "\n", encoding="utf-8")
    spans = repomap.extract_outline(target)
    assert [s.format() for s in spans] == expected


def test_outline_missing_file_returns_nonzero(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repomap = _load_repomap()
    rc = repomap.main(["outline", str(tmp_path / "missing.py")])
    assert rc == 1
    assert capsys.readouterr().err


def test_map_deterministic_cached_and_invalidated_on_sha_change(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repomap = _load_repomap()
    repo = _init_repo(tmp_path)
    sha1 = _git(repo, "rev-parse", "HEAD")

    assert repomap.main(["map", "--repo", str(repo), "--budget", "1500"]) == 0
    first_out = capsys.readouterr().out
    assert "src/alpha.py" in first_out
    assert "Alpha:1-3" in first_out
    assert "helper:5-6" in first_out

    cache_file = repo / ".agency" / "repomap.txt"
    assert cache_file.is_file()
    cache_raw = cache_file.read_text(encoding="utf-8")
    assert sha1 in cache_raw.splitlines()[0]

    # Second run at the same HEAD SHA must use cache without calling extract_outline.
    def _should_not_parse(_path: Path) -> list[Any]:
        raise AssertionError("extract_outline called on cache hit")

    monkeypatch.setattr(repomap, "extract_outline", _should_not_parse)
    assert repomap.main(["map", "--repo", str(repo), "--budget", "1500"]) == 0
    second_out = capsys.readouterr().out
    assert second_out == first_out

    # Restore extract_outline and make a new commit changing HEAD SHA.
    monkeypatch.undo()
    (repo / "src" / "beta.py").write_text("def beta_fn() -> int:\n    return 2\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "add beta")
    sha2 = _git(repo, "rev-parse", "HEAD")
    assert sha2 != sha1

    assert repomap.main(["map", "--repo", str(repo), "--budget", "1500"]) == 0
    third_out = capsys.readouterr().out
    assert "beta_fn:1-2" in third_out
    assert sha2 in cache_file.read_text(encoding="utf-8").splitlines()[0]


def test_map_respects_token_budget(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repomap = _load_repomap()
    repo = _init_repo(tmp_path)
    for idx in range(25):
        (repo / "src" / f"mod_{idx:02d}.py").write_text(
            f"def func_{idx:02d}_long_symbol_name() -> int:\n    return {idx}\n",
            encoding="utf-8",
        )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "many modules")

    budget = 60  # ~240 chars max
    assert repomap.main(["map", "--repo", str(repo), "--budget", str(budget)]) == 0
    out = capsys.readouterr().out
    assert out
    assert len(out) <= budget * 4


def test_pack_strips_metadata_and_includes_expected_and_test_outlines(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repomap = _load_repomap()
    repo = _init_repo(tmp_path)
    # Add enough modules to verify pack still keeps total output under 2,500 tokens.
    for idx in range(40):
        (repo / "src" / f"extra_{idx:02d}.py").write_text(
            f"class Extra{idx:02d}:\n    def work(self) -> int:\n        return {idx}\n",
            encoding="utf-8",
        )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "add extras")

    fake_issue = {
        "number": 34,
        "title": "Improve Alpha behaviour",
        "body": (
            "Part of spec #31.\n\n"
            "## Behaviour\nMake Alpha.run return 42.\n\n"
            "## Expected files\n- `src/alpha.py`\n"
        ),
        "labels": [
            {
                "id": "LA_kwDOV9g9BM8AAAADFVCNKA",
                "name": "ready-for-agent",
                "description": "Ready for pickup",
                "color": "FACC15",
            }
        ],
        "url": "https://github.com/example/repo/issues/34",
        "node_id": "I_kwDO123456",
        "author": {"login": "bot", "is_bot": True},
    }

    orig_run = repomap._run_cmd

    def _fake_run(cmd: list[str], cwd: Path, timeout: int = 15) -> str:
        if cmd[0].endswith(("agent-gh", "gh")):
            return "Working...\r\n" + json.dumps(fake_issue)
        if cmd[0] == "git":
            return orig_run(cmd, cwd, timeout)
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(
        repomap.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "agent-gh" else None
    )
    monkeypatch.setattr(repomap, "_run_cmd", _fake_run)

    assert repomap.main(["pack", "#34", "--repo", str(repo)]) == 0
    bundle = capsys.readouterr().out

    # Under 2,500 tokens (~4 chars/token => < 10,000 chars)
    assert len(bundle) < 2500 * 4
    assert repomap.estimate_tokens(bundle) < 2500

    # Ticket body & stripped label name present
    assert "#34" in bundle
    assert "Improve Alpha behaviour" in bundle
    assert "Make Alpha.run return 42." in bundle
    assert "ready-for-agent" in bundle

    # Noisy GitHub API metadata stripped
    assert "LA_kwDOV9g9BM8AAAADFVCNKA" not in bundle
    assert "FACC15" not in bundle
    assert "I_kwDO123456" not in bundle
    assert "Ready for pickup" not in bundle
    assert "https://github.com/example/repo/issues/34" not in bundle

    # Expected file outline AND matching test file outline present
    assert "src/alpha.py" in bundle
    assert "Alpha.run:2-3" in bundle
    assert "tests/test_alpha.py" in bundle
    assert "test_alpha_run:1-2" in bundle

    # Repo map section also present and cache file written
    assert (repo / ".agency" / "repomap.txt").is_file()
    assert "src/extra_00.py" in bundle or "Repo map" in bundle


def test_map_determinism_and_budget_change_rebuilds(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repomap = _load_repomap()
    repo = _init_repo(tmp_path)

    assert repomap.main(["map", "--repo", str(repo), "--budget", "1500"]) == 0
    out_a = capsys.readouterr().out
    assert repomap.main(["map", "--repo", str(repo), "--budget", "1500", "--no-cache"]) == 0
    out_b = capsys.readouterr().out
    assert out_a == out_b

    assert repomap.main(["map", "--repo", str(repo), "--budget", "25"]) == 0
    out_small = capsys.readouterr().out
    assert len(out_small) <= 25 * 4
    assert "budget=25" in (repo / ".agency" / "repomap.txt").read_text(encoding="utf-8").splitlines()[0]


def test_pack_ignores_traversal_and_marks_new_files(tmp_path: Path) -> None:
    repomap = _load_repomap()
    repo = _init_repo(tmp_path)
    issue = {
        "number": 99,
        "title": "New module",
        "body": "## Expected files\n- `../../etc/passwd`\n- `src/brand_new.py`\n",
        "labels": [],
    }
    bundle = repomap.pack_ticket(99, repo, issue_data=issue)
    outlines_part = bundle.split("## Outlines", 1)[1].split("## Repo map", 1)[0]
    assert "passwd" not in outlines_part
    assert "src/brand_new.py: (new file)" in outlines_part
    assert repomap.estimate_tokens(bundle) < 2500


def test_format_file_entry_caps_symbols_with_overflow_marker() -> None:
    repomap = _load_repomap()
    spans = [repomap.SymbolSpan(f"fn_{idx}", idx * 2 + 1, idx * 2 + 2) for idx in range(20)]

    entry = repomap._format_file_entry("src/many.py", spans)
    assert entry.startswith("src/many.py: fn_0:1-2, ")
    assert "fn_7:15-16" in entry
    assert "fn_8:" not in entry
    assert entry.endswith(", +12")

    # Under or equal to the cap should not show an overflow suffix.
    short_entry = repomap._format_file_entry("src/few.py", spans[:8])
    assert "fn_7:15-16" in short_entry
    assert "+" not in short_entry


def test_map_30_files_with_many_symbols_fits_broad_structure_in_default_budget(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repomap = _load_repomap()
    repo = _init_repo(tmp_path)
    for file_idx in range(30):
        body = "\n\n".join(
            f"def symbol_{file_idx:02d}_{sym_idx:02d}_handler() -> int:\n    return {sym_idx}"
            for sym_idx in range(25)
        )
        (repo / "src" / f"module_{file_idx:02d}.py").write_text(body + "\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "add 30 dense modules")

    assert repomap.main(["map", "--repo", str(repo), "--budget", "1500"]) == 0
    out = capsys.readouterr().out
    assert len(out) <= 1500 * 4
    lines = [line for line in out.splitlines() if line.strip()]
    # With per-file symbol capping, substantially more than 14 files fit in the 1500-token budget.
    module_lines = [line for line in lines if line.startswith("src/module_")]
    assert len(module_lines) >= 25
    assert all(", +17" in line or "+" in line for line in module_lines)
