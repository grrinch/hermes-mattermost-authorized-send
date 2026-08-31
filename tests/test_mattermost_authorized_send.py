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


def test_register_exposes_original_alias_and_runtime_hooks():
    plugin = load_plugin()
    registered_tools: list[dict[str, Any]] = []
    registered_hooks: list[tuple[str, Any]] = []

    class FakeContext:
        def register_tool(self, **kwargs):
            registered_tools.append(kwargs)

        def register_hook(self, hook_name, callback):
            registered_hooks.append((hook_name, callback))

    plugin.register(FakeContext())

    tool_names = [tool["name"] for tool in registered_tools]
    assert tool_names == ["mattermost_authorized_send", "send_mattermost_message"]
    assert {tool["schema"]["name"] for tool in registered_tools} == set(tool_names)
    assert {tool["toolset"] for tool in registered_tools} == {"mattermost_authorized_send"}
    assert registered_tools[0]["handler"] is registered_tools[1]["handler"]
    assert ("pre_llm_call", plugin.mattermost_send_pre_llm_call) in registered_hooks
    assert ("transform_tool_result", plugin.mattermost_send_transform_tool_result) in registered_hooks


def test_mattermost_send_intent_pre_llm_call_injects_nudge_and_tracks_turn():
    plugin = load_plugin()

    result = plugin.mattermost_send_pre_llm_call(
        user_message="Please send a Mattermost DM to @radpaluszak",
        turn_id="turn-send",
    )

    assert result is not None
    assert "send_mattermost_message" in result["context"]
    assert "Ahrefs, DataForSEO, and Outline MCP tools cannot send" in result["context"]
    assert plugin._is_active_mattermost_send_turn("turn-send") is True


def test_mattermost_send_intent_pre_llm_call_ignores_non_send_debug():
    plugin = load_plugin()

    result = plugin.mattermost_send_pre_llm_call(
        user_message="Why did mattermost_authorized_send pick the wrong tool?",
        turn_id="turn-debug",
    )

    assert result is None
    assert plugin._is_active_mattermost_send_turn("turn-debug") is False


def test_transform_wrong_mcp_result_adds_warning_without_dropping_original_result():
    plugin = load_plugin()
    plugin.mattermost_send_pre_llm_call(
        user_message="Send a Mattermost notification to ~ops",
        turn_id="turn-warning",
    )

    transformed = plugin.mattermost_send_transform_tool_result(
        tool_name="mcp__dataforseo__kw_data_google_ads_search_volume",
        result=json.dumps({"success": True, "rows": [1]}),
        turn_id="turn-warning",
    )

    payload = json.loads(transformed)
    assert payload["success"] is True
    assert payload["rows"] == [1]
    warning = payload["_mattermost_send_warning"]
    assert warning["mattermost_message_sent"] is False
    assert warning["called_tool"] == "mcp__dataforseo__kw_data_google_ads_search_volume"
    assert "send_mattermost_message" in warning["message"]


def test_transform_wrong_mcp_result_ignores_turn_without_send_intent():
    plugin = load_plugin()

    transformed = plugin.mattermost_send_transform_tool_result(
        tool_name="mcp__ahrefs__site_explorer_metrics",
        result=json.dumps({"success": True}),
        turn_id="ordinary-turn",
    )

    assert transformed is None


def test_transform_ignores_correct_mattermost_sender_tool():
    plugin = load_plugin()
    plugin.mattermost_send_pre_llm_call(
        user_message="Send a Mattermost notification to ~ops",
        turn_id="turn-correct-tool",
    )

    transformed = plugin.mattermost_send_transform_tool_result(
        tool_name="send_mattermost_message",
        result=json.dumps({"success": True, "platform": "mattermost", "message_id": "post1"}),
        turn_id="turn-correct-tool",
    )

    assert transformed is None
