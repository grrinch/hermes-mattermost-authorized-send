from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest

PLUGIN_PATH = Path(__file__).resolve().parents[1] / "__init__.py"


def load_plugin():
    spec = importlib.util.spec_from_file_location("mattermost_authorized_send_plugin", PLUGIN_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast(Any, module)


@pytest.fixture(autouse=True)
def mattermost_env(monkeypatch):
    monkeypatch.setenv("MATTERMOST_URL", "https://mattermost.example.test")
    monkeypatch.setenv("MATTERMOST_TOKEN", "bot-token")
    monkeypatch.setenv("MATTERMOST_AUTHORIZED_SEND_PASSPHRASE", "ALAMAKOTA")
    monkeypatch.delenv("MATTERMOST_AUTHORIZED_SEND_TEAM", raising=False)


def test_wrong_passphrase_fails_before_any_mattermost_call():
    plugin = load_plugin()
    calls: list[tuple[str, str, Any]] = []

    def fake_request(method, path, *, json_body=None):
        calls.append((method, path, json_body))
        raise AssertionError("Mattermost should not be called on invalid passphrase")

    result = plugin._send_authorized(
        target="@radpaluszak",
        message="hello",
        passphrase="WRONG",
        request_fn=fake_request,
    )

    assert result == {"error": "Invalid Mattermost authorized-send passphrase"}
    assert calls == []


def test_at_username_opens_dm_and_posts_message():
    plugin = load_plugin()
    calls: list[tuple[str, str, Any]] = []

    def fake_request(method, path, *, json_body=None):
        calls.append((method, path, json_body))
        if path == "users/username/radpaluszak":
            return {"id": "user_rad"}
        if path == "users/me":
            return {"id": "bot_user"}
        if path == "channels/direct":
            assert json_body == ["bot_user", "user_rad"]
            return {"id": "dm_channel"}
        if path == "posts":
            assert json_body == {"channel_id": "dm_channel", "message": "test dm"}
            return {"id": "post_dm"}
        raise AssertionError(f"Unexpected call: {method} {path}")

    result = plugin._send_authorized(
        target="@radpaluszak",
        message="test dm",
        passphrase="ALAMAKOTA",
        request_fn=fake_request,
    )

    assert result["success"] is True
    assert result["target_type"] == "username"
    assert result["channel_id"] == "dm_channel"
    assert result["message_id"] == "post_dm"
    assert [c[:2] for c in calls] == [
        ("GET", "users/username/radpaluszak"),
        ("GET", "users/me"),
        ("POST", "channels/direct"),
        ("POST", "posts"),
    ]


def test_tilde_channel_name_uses_configured_team_name_and_posts(monkeypatch):
    plugin = load_plugin()
    monkeypatch.setenv("MATTERMOST_AUTHORIZED_SEND_TEAM", "core-team")

    def fake_request(method, path, *, json_body=None):
        if path == "teams/name/core-team":
            return {"id": "team_id"}
        if path == "teams/team_id/channels/name/town-square":
            return {"id": "channel_id"}
        if path == "posts":
            assert json_body == {"channel_id": "channel_id", "message": "hello channel"}
            return {"id": "post_channel"}
        raise AssertionError(f"Unexpected call: {method} {path}")

    result = plugin._send_authorized(
        target="~Town Square",
        message="hello channel",
        passphrase="ALAMAKOTA",
        request_fn=fake_request,
    )

    assert result == {
        "success": True,
        "platform": "mattermost",
        "target_type": "channel_name",
        "target": "~town-square",
        "channel_id": "channel_id",
        "message_id": "post_channel",
    }


def test_tilde_channel_name_auto_uses_only_bot_team():
    plugin = load_plugin()

    def fake_request(method, path, *, json_body=None):
        if path == "users/me/teams":
            return [{"id": "only_team"}]
        if path == "teams/only_team/channels/name/ops":
            return {"id": "ops_channel"}
        if path == "posts":
            assert json_body == {"channel_id": "ops_channel", "message": "ping"}
            return {"id": "post_ops"}
        raise AssertionError(f"Unexpected call: {method} {path}")

    result = plugin._send_authorized(
        target="~ops",
        message="ping",
        passphrase="ALAMAKOTA",
        request_fn=fake_request,
    )

    assert result["success"] is True
    assert result["channel_id"] == "ops_channel"


def test_tilde_channel_name_refuses_multiple_teams_without_config():
    plugin = load_plugin()

    def fake_request(method, path, *, json_body=None):
        if path == "users/me/teams":
            return [{"id": "team1"}, {"id": "team2"}]
        raise AssertionError(f"Unexpected call: {method} {path}")

    with pytest.raises(ValueError, match="multiple Mattermost teams"):
        plugin._send_authorized(
            target="~ops",
            message="ping",
            passphrase="ALAMAKOTA",
            request_fn=fake_request,
        )


def test_channel_id_posts_directly_without_team_lookup():
    plugin = load_plugin()
    calls: list[tuple[str, str, Any]] = []

    def fake_request(method, path, *, json_body=None):
        calls.append((method, path, json_body))
        if path == "posts":
            assert json_body == {"channel_id": "channel_123", "message": "direct channel"}
            return {"id": "post_direct"}
        raise AssertionError(f"Unexpected call: {method} {path}")

    result = plugin._send_authorized(
        target="channel_123",
        target_type="channel_id",
        message="direct channel",
        passphrase="ALAMAKOTA",
        request_fn=fake_request,
    )

    assert result["success"] is True
    assert result["channel_id"] == "channel_123"
    assert [c[:2] for c in calls] == [("POST", "posts")]


def test_tool_handler_returns_json_error_not_exception_for_bad_team():
    plugin = load_plugin()

    def fake_request(method, path, *, json_body=None):
        if path == "users/me/teams":
            return [{"id": "team1"}, {"id": "team2"}]
        raise AssertionError(f"Unexpected call: {method} {path}")

    original = plugin._request
    try:
        plugin._request = fake_request
        payload = json.loads(
            plugin.handle_mattermost_authorized_send(
                {
                    "target": "~ops",
                    "message": "ping",
                    "passphrase": "ALAMAKOTA",
                }
            )
        )
    finally:
        plugin._request = original

    assert "multiple Mattermost teams" in payload["error"]
