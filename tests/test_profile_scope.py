"""Exercise sender authorization and tool exposure with Hermes profile scopes."""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from agent import secret_scope
from tools.registry import ToolRegistry, invalidate_check_fn_cache

SOURCE = Path(__file__).resolve().parents[1] / "__init__.py"
TOOLS = {"mattermost_authorized_send", "send_mattermost_message"}
URL = "MATTERMOST_URL"
TOKEN = "MATTERMOST_TOKEN"
PASS = "MATTERMOST_AUTHORIZED_SEND_PASSPHRASE"
TEAM = "MATTERMOST_AUTHORIZED_SEND_TEAM"


def settings(profile):
    return {
        URL: f"https://{profile}.invalid",
        TOKEN: f"{profile}-test-token",
        PASS: f"{profile}-test-phrase",
        TEAM: f"{profile}-team",
    }


@pytest.fixture
def sender(monkeypatch, tmp_path):
    for key in (URL, TOKEN, PASS, TEAM):
        monkeypatch.delenv(key, raising=False)
    spec = importlib.util.spec_from_file_location("mattermost_scoped_sender_test", SOURCE)
    assert spec is not None and spec.loader is not None
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    registry = ToolRegistry()
    plugin.register(SimpleNamespace(register_tool=registry.register, register_hook=lambda *_: None))
    active = secret_scope.is_multiplex_active()
    secret_scope.set_multiplex_active(True)
    invalidate_check_fn_cache()
    try:
        yield plugin, registry, tmp_path
    finally:
        secret_scope.set_multiplex_active(active)
        invalidate_check_fn_cache()


def visible(registry):
    return {entry["function"]["name"] for entry in registry.get_definitions(TOOLS, quiet=True)}


def test_scoped_settings_expose_both_tool_schemas(sender):
    _, registry, home = sender
    token = secret_scope.set_secret_scope(settings("routed"), profile_home=str(home))
    try:
        assert visible(registry) == TOOLS
    finally:
        secret_scope.reset_secret_scope(token)


def test_missing_scoped_settings_do_not_use_launch_environment(sender, monkeypatch):
    _, registry, home = sender
    for key, value in settings("launch").items():
        monkeypatch.setenv(key, value)
    token = secret_scope.set_secret_scope({}, profile_home=str(home))
    try:
        assert visible(registry) == set()
    finally:
        secret_scope.reset_secret_scope(token)


def test_launch_passphrase_cannot_authorize_routed_profile(sender, monkeypatch):
    plugin, _, home = sender
    launch = settings("launch")
    for key, value in launch.items():
        monkeypatch.setenv(key, value)
    token = secret_scope.set_secret_scope(settings("routed"), profile_home=str(home))

    def no_network(*args, **kwargs):
        pytest.fail("An unauthorized send must not reach Mattermost")

    monkeypatch.setattr(plugin.urllib.request, "urlopen", no_network)
    try:
        result = plugin._send_authorized(
            target="~town-square", message="synthetic", passphrase=launch[PASS]
        )
        assert result == {"error": "Invalid Mattermost authorized-send passphrase"}
    finally:
        secret_scope.reset_secret_scope(token)


@pytest.mark.parametrize("name", sorted(TOOLS))
def test_both_aliases_send_with_scoped_url_token_passphrase_and_team(sender, monkeypatch, name):
    plugin, registry, home = sender
    own = settings("routed")
    for key, value in settings("launch").items():
        monkeypatch.setenv(key, value)
    paths = (
        "/api/v4/teams/name/routed-team",
        "/api/v4/teams/team-id/channels/name/town-square",
        "/api/v4/posts",
    )
    seen = []

    def stub(request, timeout):
        assert request.full_url.startswith(own[URL] + "/api/v4/")
        assert request.get_header("Authorization") == f"Bearer {own[TOKEN]}"
        path = request.full_url.removeprefix(own[URL])
        seen.append((request.get_method(), path))
        if path == paths[-1]:
            assert json.loads(request.data) == {"channel_id": "channel-id", "message": "synthetic"}
        ids = dict(zip(paths, ("team-id", "channel-id", "post-id")))
        return io.BytesIO(json.dumps({"id": ids[path]}).encode())

    monkeypatch.setattr(plugin.urllib.request, "urlopen", stub)
    token = secret_scope.set_secret_scope(own, profile_home=str(home))
    try:
        reply = registry.dispatch(
            name, {"target": "~town-square", "message": "synthetic", "passphrase": own[PASS]}
        )
        assert isinstance(reply, str)
        result = json.loads(reply)
        assert result["success"] is True
        assert result["message_id"] == "post-id"
        assert seen == [("GET", paths[0]), ("GET", paths[1]), ("POST", paths[2])]
    finally:
        secret_scope.reset_secret_scope(token)
