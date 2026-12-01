"""Shared pytest fixtures for groundhog-agency tests."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_agency_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent tests from writing fixtures into the user's real ~/.agency/ directory."""
    monkeypatch.setenv("AGENCY_HOME", str(tmp_path / ".agency"))
