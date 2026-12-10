"""Regression tests for Actor entrypoint import safety and Standby port resolution."""

from __future__ import annotations

import importlib

import pytest


def test_import_src_main_succeeds() -> None:
    """P0-1 regression guard: ensure `import src.main` never fails due to SDK/Pydantic conflicts."""
    mod = importlib.import_module("src.main")
    assert callable(mod.main)
    assert callable(mod.resolve_standby_port)


def test_resolve_standby_port_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    """P0-3 regression guard: ACTOR_STANDBY_PORT -> APIFY_CONTAINER_PORT -> 4321."""
    from src.main import resolve_standby_port

    monkeypatch.delenv("ACTOR_STANDBY_PORT", raising=False)
    monkeypatch.delenv("APIFY_CONTAINER_PORT", raising=False)
    assert resolve_standby_port() == 4321

    monkeypatch.setenv("APIFY_CONTAINER_PORT", "8081")
    assert resolve_standby_port() == 8081

    monkeypatch.setenv("ACTOR_STANDBY_PORT", "9090")
    assert resolve_standby_port() == 9090

    monkeypatch.setenv("ACTOR_STANDBY_PORT", "not-a-port")
    monkeypatch.delenv("APIFY_CONTAINER_PORT", raising=False)
    assert resolve_standby_port() == 4321
