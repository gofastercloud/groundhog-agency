"""Tests for the Antigravity plugin audit/stash helper (agy_plugins.py)."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
AGY_PLUGINS_PATH = ROOT / "harness" / "runtime" / "plugins.py"
ENV_PATH = ROOT / "harness" / "runtime" / "env.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("agy_plugins", AGY_PLUGINS_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["agy_plugins"] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_plugin(
    plugins_dir: Path,
    name: str,
    *,
    skills: int = 0,
    mcp_servers: tuple[str, ...] = (),
    rules: int = 0,
    disabled_in_manifest: bool = False,
) -> Path:
    p = plugins_dir / name
    p.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, object] = {"name": name}
    if disabled_in_manifest:
        manifest["disabled"] = True
    (p / "plugin.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    if skills:
        for i in range(skills):
            sdir = p / "skills" / f"{name}-skill-{i}"
            sdir.mkdir(parents=True, exist_ok=True)
            (sdir / "SKILL.md").write_text(
                (
                    f"---\nname: {name}-skill-{i}\n"
                    f"description: Skill {i} for {name} plugin workflows.\n---\n\n# Body\n"
                ),
                encoding="utf-8",
            )
    if mcp_servers:
        (p / "mcp_config.json").write_text(
            json.dumps({"mcpServers": {s: {"command": "echo"} for s in mcp_servers}}, indent=2) + "\n",
            encoding="utf-8",
        )
    if rules:
        rdir = p / "rules"
        rdir.mkdir(parents=True, exist_ok=True)
        for i in range(rules):
            (rdir / f"rule-{i}.md").write_text(f"# Rule {i}\n" + ("word " * 40) + "\n", encoding="utf-8")
    return p


# ------------------------------------------------------------------ compatibility


def test_agy_plugins_parses_with_python39_syntax_and_is_stdlib_only() -> None:
    for path in (AGY_PLUGINS_PATH, ENV_PATH):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path), feature_version=(3, 9))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert imported <= sys.stdlib_module_names


def test_runtime_env_isolates_host_env_vars_and_paths() -> None:
    spec = importlib.util.spec_from_file_location("runtime_env_test", ENV_PATH)
    assert spec and spec.loader
    env_mod = importlib.util.module_from_spec(spec)
    sys.modules["runtime_env_test"] = env_mod
    spec.loader.exec_module(env_mod)

    assert env_mod.conversation_id({"ANTIGRAVITY_CONVERSATION_ID": "conv-1"}) == "conv-1"
    assert env_mod.conversation_id({"AGY_CONVERSATION_ID": "conv-2"}) == "conv-2"
    assert env_mod.conversation_id({}) == ""
    assert env_mod.runtime_label({}) == "agy"
    assert env_mod.runtime_label({"AGENCY_HARNESS": "custom"}) == "custom"
    assert env_mod.plugin_config_dir({}) == env_mod.DEFAULT_PLUGIN_CONFIG_DIR
    assert env_mod.plugin_config_dir({"AGENCY_PLUGIN_CONFIG_DIR": "/tmp/cfg"}) == Path("/tmp/cfg")
    assert env_mod.plugin_stash_dir({}) == env_mod.DEFAULT_PLUGIN_STASH_DIR
    assert env_mod.plugin_stash_dir({"AGENCY_PLUGIN_STASH_DIR": "/tmp/stash"}) == Path("/tmp/stash")


# ------------------------------------------------------------------ audit


def test_audit_counts_skills_mcp_rules_and_respects_enabled_state(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mod = _load()
    cfg_dir = tmp_path / "gemini-config"
    plugins_dir = cfg_dir / "plugins"
    stash_dir = tmp_path / "plugins-stash"

    _make_plugin(plugins_dir, "cloudflare", skills=6, mcp_servers=("cloudflare",), rules=1)
    _make_plugin(plugins_dir, "notion", skills=4, mcp_servers=("notion",))
    _make_plugin(plugins_dir, "gmail", skills=1)
    _make_plugin(plugins_dir, "disabled-by-cfg", skills=5, mcp_servers=("x",))
    _make_plugin(plugins_dir, "disabled-by-manifest", skills=3, disabled_in_manifest=True)

    # Link a local plugin repo via symlink
    external_repo = tmp_path / "external-worldbuilder"
    _make_plugin(external_repo.parent, external_repo.name, skills=3, mcp_servers=("fal",))
    (plugins_dir / "worldbuilder").symlink_to(external_repo)

    (cfg_dir / "config.json").write_text(
        json.dumps(
            {
                "plugins": {
                    "cloudflare": {"installedFrom": {"id": "partner/cloudflare"}},
                    "disabled-by-cfg": {"enabled": False},
                    "worldbuilder": {"enabled": True},
                }
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    rc = mod.main(["audit", "--config-dir", str(cfg_dir), "--stash-dir", str(stash_dir)])
    assert rc == 0
    out = capsys.readouterr().out

    assert "cloudflare" in out
    assert "worldbuilder" in out
    assert "disabled" in out.lower()
    assert "--plugins" in out
    assert "stash" in out

    report = mod.audit_plugins(cfg_dir, stash_dir=stash_dir)
    by_name = {p.name: p for p in report.plugins}
    assert by_name["cloudflare"].enabled is True
    assert by_name["cloudflare"].skills == 6
    assert by_name["cloudflare"].mcp_servers == 1
    assert by_name["cloudflare"].rules == 1
    assert by_name["disabled-by-cfg"].enabled is False
    assert by_name["disabled-by-manifest"].enabled is False
    assert by_name["worldbuilder"].enabled is True
    assert by_name["worldbuilder"].is_symlink is True
    assert report.enabled_count == 4
    assert report.disabled_count == 2
    assert report.total_skills == 6 + 4 + 1 + 3
    assert report.total_mcp_servers == 3
    assert report.total_est_tokens > 0
    assert set(report.stash_candidates) == {"cloudflare", "notion", "worldbuilder"}
    assert report.keep_global == ["gmail"]


def test_audit_json_and_missing_dirs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mod = _load()
    missing_cfg = tmp_path / "nope"
    rc = mod.main(["audit", "--config-dir", str(missing_cfg), "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["enabled_count"] == 0
    assert payload["plugins"] == []


# ------------------------------------------------------------------ stash


def test_stash_dry_run_never_mutates_disk(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mod = _load()
    cfg_dir = tmp_path / "gemini-config"
    plugins_dir = cfg_dir / "plugins"
    stash_dir = tmp_path / "plugins-stash"

    _make_plugin(plugins_dir, "cloudflare", skills=2, mcp_servers=("cloudflare",))
    _make_plugin(plugins_dir, "notion", skills=2, mcp_servers=("notion",))
    cfg_data = {
        "plugins": {
            "cloudflare": {"installedFrom": {"id": "p/cloudflare"}},
            "notion": {"installedFrom": {"id": "p/notion"}},
        },
        "userSettings": {"autoExecutionPolicy": "EAGER"},
    }
    cfg_text = json.dumps(cfg_data, indent=2) + "\n"
    (cfg_dir / "config.json").write_text(cfg_text, encoding="utf-8")

    rc = mod.main(
        [
            "stash",
            "cloudflare",
            "notion",
            "--config-dir",
            str(cfg_dir),
            "--stash-dir",
            str(stash_dir),
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out

    # Nothing mutated on disk
    assert (plugins_dir / "cloudflare").is_dir()
    assert (plugins_dir / "notion").is_dir()
    assert not stash_dir.exists()
    assert (cfg_dir / "config.json").read_text(encoding="utf-8") == cfg_text
    assert [p.name for p in cfg_dir.iterdir() if p.name.startswith("config.json.bak")] == []

    # Output explains dry run and prints .agents/plugins.json snippet
    assert "dry-run" in out.lower() or "dry run" in out.lower()
    assert "--apply" in out
    assert '"entries"' in out
    assert '"include_only"' in out
    assert "cloudflare" in out and "notion" in out


def test_stash_apply_moves_plugins_handles_symlinks_and_backs_up_config(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mod = _load()
    cfg_dir = tmp_path / "gemini-config"
    plugins_dir = cfg_dir / "plugins"
    stash_dir = tmp_path / "plugins-stash"

    _make_plugin(plugins_dir, "cloudflare", skills=3, mcp_servers=("cloudflare",))
    _make_plugin(plugins_dir, "gmail", skills=1)

    # Real external project linked as a symlink inside plugins/
    real_project = tmp_path / "projects" / "worldbuilder"
    _make_plugin(real_project.parent, real_project.name, skills=2, mcp_servers=("fal",))
    sentinel = real_project / "WORLD_DATA.md"
    sentinel.write_text("precious user project data\n", encoding="utf-8")
    (plugins_dir / "worldbuilder").symlink_to(real_project)

    # Relative symlink case too
    rel_target = tmp_path / "rel-plugin"
    _make_plugin(rel_target.parent, rel_target.name, skills=1)
    (plugins_dir / "relplug").symlink_to(Path("..") / ".." / "rel-plugin")

    original_cfg = {
        "plugins": {
            "cloudflare": {"installedFrom": {"id": "p/cloudflare"}},
            "gmail": {"installedFrom": {"id": "g/gmail"}},
            "worldbuilder": {"enabled": True},
        },
        "userSettings": {"autoExecutionPolicy": "EAGER"},
    }
    original_cfg_text = json.dumps(original_cfg, indent=2) + "\n"
    (cfg_dir / "config.json").write_text(original_cfg_text, encoding="utf-8")

    rc = mod.main(
        [
            "stash",
            "cloudflare",
            "worldbuilder",
            "relplug",
            "--config-dir",
            str(cfg_dir),
            "--stash-dir",
            str(stash_dir),
            "--apply",
        ]
    )
    assert rc == 0
    _ = capsys.readouterr().out

    # Moved out of global plugins/
    assert not (plugins_dir / "cloudflare").exists()
    assert not (plugins_dir / "worldbuilder").exists()
    assert not (plugins_dir / "worldbuilder").is_symlink()
    assert not (plugins_dir / "relplug").exists()
    assert not (plugins_dir / "relplug").is_symlink()
    # Unstashed plugin untouched
    assert (plugins_dir / "gmail").is_dir()

    # Moved into stash_dir
    assert (stash_dir / "cloudflare" / "plugin.json").is_file()
    stashed_wb = stash_dir / "worldbuilder"
    assert stashed_wb.is_symlink()
    assert Path(os.readlink(stashed_wb)) == real_project
    # Original symlink target directory and contents completely intact!
    assert real_project.is_dir()
    assert sentinel.read_text(encoding="utf-8") == "precious user project data\n"

    # Relative symlink was resolved so it still points to rel_target from stash_dir
    stashed_rel = stash_dir / "relplug"
    assert stashed_rel.is_symlink()
    assert stashed_rel.resolve() == rel_target.resolve()

    # config.json was backed up with original content and updated cleanly
    backups = [p for p in cfg_dir.iterdir() if p.name.startswith("config.json.bak")]
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original_cfg_text

    updated_cfg = json.loads((cfg_dir / "config.json").read_text(encoding="utf-8"))
    assert updated_cfg["userSettings"] == {"autoExecutionPolicy": "EAGER"}
    assert "cloudflare" not in updated_cfg["plugins"]
    assert "worldbuilder" not in updated_cfg["plugins"]
    assert "gmail" in updated_cfg["plugins"]


def test_stash_preflights_errors_before_mutating(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mod = _load()
    cfg_dir = tmp_path / "gemini-config"
    plugins_dir = cfg_dir / "plugins"
    stash_dir = tmp_path / "plugins-stash"
    _make_plugin(plugins_dir, "cloudflare", skills=1)

    # One valid, one missing -> must fail without moving cloudflare
    rc = mod.main(
        [
            "stash",
            "cloudflare",
            "nonexistent",
            "--config-dir",
            str(cfg_dir),
            "--stash-dir",
            str(stash_dir),
            "--apply",
        ]
    )
    assert rc != 0
    assert (plugins_dir / "cloudflare").is_dir()
    assert not stash_dir.exists()

    # Path traversal rejected
    rc2 = mod.main(
        [
            "stash",
            "../escape",
            "--config-dir",
            str(cfg_dir),
            "--stash-dir",
            str(stash_dir),
            "--apply",
        ]
    )
    assert rc2 != 0
    err = capsys.readouterr().err
    assert err

    # Existing destination in stash_dir blocks overwrite
    (stash_dir / "cloudflare").mkdir(parents=True)
    rc3 = mod.main(
        [
            "stash",
            "cloudflare",
            "--config-dir",
            str(cfg_dir),
            "--stash-dir",
            str(stash_dir),
            "--apply",
        ]
    )
    assert rc3 != 0
    assert (plugins_dir / "cloudflare").is_dir()


def test_harness_skills_use_only_agency_prefixed_directories() -> None:
    skills_dir = ROOT / "harness" / "core" / "skills"
    dirs = sorted(p.name for p in skills_dir.iterdir() if p.is_dir())
    expected = [
        "agency-architect",
        "agency-frontend-design",
        "agency-full-auto",
        "agency-handoff",
        "agency-humanizer",
        "agency-next",
        "agency-next-all",
        "agency-research",
        "agency-retro",
        "agency-spec",
    ]
    assert dirs == expected
    assert all(name.startswith("agency-") for name in dirs)
    for name in dirs:
        assert not (skills_dir / name.removeprefix("agency-")).exists()
