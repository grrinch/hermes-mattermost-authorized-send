"""Mattermost authorized sender plugin.

A profile-local Hermes tool that sends Mattermost messages only when the
caller supplies a passphrase.  It deliberately does not import or patch the
bundled Mattermost platform plugin; direct REST calls keep this plugin isolated
from platform-plugin implementation churn.
"""

from __future__ import annotations

import hmac
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Optional, Tuple, cast

TOOL_NAME = "mattermost_authorized_send"
PASSPHRASE_ENV = "MATTERMOST_AUTHORIZED_SEND_PASSPHRASE"
TEAM_ENV = "MATTERMOST_AUTHORIZED_SEND_TEAM"

MATTERMOST_AUTHORIZED_SEND_SCHEMA: Dict[str, Any] = {
    "name": TOOL_NAME,
    "description": (
        "Send a Mattermost message after verifying a shared passphrase. "
        "Targets support @username for DMs, ~channel-name for channels, "
        "or explicit target_type values: username, email, user_id, "
        "channel_id, channel_name. Use only when the user explicitly asks "
        "to send a Mattermost message and provides the passphrase."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "target": {
                "type": "string",
                "description": (
                    "Recipient/channel. Examples: @radpaluszak, "
                    "~town-square, user@example.com, a Mattermost user ID, "
                    "or a Mattermost channel ID."
                ),
            },
            "message": {
                "type": "string",
                "description": "Message text to send to Mattermost.",
            },
            "passphrase": {
                "type": "string",
                "description": (
                    "Shared confirmation passphrase. Must match the profile .env "
                    "variable MATTERMOST_AUTHORIZED_SEND_PASSPHRASE. This is not "
                    "a secret password: it is provided in the prompt/tool call and "
                    "may be sent upstream to the configured LLM provider."
                ),
            },
            "target_type": {
                "type": "string",
                "enum": [
                    "auto",
                    "username",
                    "email",
                    "user_id",
                    "channel_id",
                    "channel_name",
                ],
                "description": (
                    "How to interpret target. Defaults to auto: @name => "
                    "username, ~name => channel_name, email-looking strings "
                    "=> email, otherwise channel_id."
                ),
            },
            "team": {
                "type": "string",
                "description": (
                    "Optional Mattermost team name or team ID used for "
                    "channel_name lookup. If omitted, the plugin uses "
                    "MATTERMOST_AUTHORIZED_SEND_TEAM or the bot's only team."
                ),
            },
        },
        "required": ["target", "message", "passphrase"],
    },
}


def _json(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _err(message: str, **extra: Any) -> str:
    payload = {"error": message}
    payload.update(extra)
    return _json(payload)


def _get_base_url() -> str:
    return os.getenv("MATTERMOST_URL", "").rstrip("/")


def _get_token() -> str:
    return os.getenv("MATTERMOST_TOKEN", "").strip()


def _check_requirements() -> bool:
    return bool(_get_base_url() and _get_token() and os.getenv(PASSPHRASE_ENV, ""))


def _verify_passphrase(provided: str) -> bool:
    expected = os.getenv(PASSPHRASE_ENV, "")
    if not expected:
        return False
    return hmac.compare_digest(str(provided or ""), expected)


def _request(
    method: str,
    path: str,
    *,
    json_body: Optional[Dict[str, Any] | list] = None,
    timeout: int = 20,
) -> Dict[str, Any]:
    """Call Mattermost REST API and return parsed JSON.

    This is intentionally stdlib-only to keep the plugin independent of the
    bundled Mattermost platform plugin and its aiohttp adapter implementation.
    """
    base_url = _get_base_url()
    token = _get_token()
    if not base_url or not token:
        raise RuntimeError("MATTERMOST_URL and MATTERMOST_TOKEN must be set")

    data = None
    headers = {"Authorization": f"Bearer {token}"}
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(
        f"{base_url}/api/v4/{path.lstrip('/')}",
        data=data,
        headers=headers,
        method=method.upper(),
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - operator-configured URL
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Mattermost API {exc.code} for {method} {path}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Mattermost network error for {method} {path}: {exc.reason}") from exc


def _quote(value: str) -> str:
    return urllib.parse.quote(value.strip(), safe="")


def _normalise_channel_name(value: str) -> str:
    stripped = value.strip().lstrip("~").strip()
    # Mattermost channel "name" is usually the URL slug; display names often
    # differ. Keep underscores, lowercase the common slug path, and turn spaces
    # into dashes as a convenience for operator-facing use.
    return stripped.lower().replace(" ", "-")


def _classify_target(target: str, target_type: str) -> Tuple[str, str]:
    t = (target or "").strip()
    kind = (target_type or "auto").strip().lower()
    if kind != "auto":
        if kind == "username":
            return kind, t.lstrip("@")
        if kind == "channel_name":
            return kind, t.lstrip("~")
        return kind, t
    if t.startswith("@") and len(t) > 1:
        return "username", t[1:]
    if t.startswith("~") and len(t) > 1:
        return "channel_name", t[1:]
    if "@" in t and "." in t.rsplit("@", 1)[-1]:
        return "email", t
    # Mattermost channel IDs are the most useful no-prefix fallback because
    # direct sending to arbitrary channels is one of this plugin's core jobs.
    return "channel_id", t


def _resolve_user_id(kind: str, value: str, request_fn: Callable[..., Dict[str, Any]]) -> str:
    if kind == "user_id":
        return value.strip()
    if kind == "username":
        data = request_fn("GET", f"users/username/{_quote(value.lstrip('@'))}")
        return str(data.get("id") or "")
    if kind == "email":
        data = request_fn("GET", f"users/email/{_quote(value)}")
        return str(data.get("id") or "")
    raise ValueError(f"Unsupported user target_type: {kind}")


def _resolve_team_id(team: str | None, request_fn: Callable[..., Dict[str, Any]]) -> str:
    configured = (team or os.getenv(TEAM_ENV, "")).strip()
    if configured:
        # Prefer team name because that is human-friendly and stable enough for
        # a private ops plugin. If name lookup fails, treat the supplied value
        # as a team ID and let the channel lookup produce the final error if it
        # is not valid.
        try:
            data = request_fn("GET", f"teams/name/{_quote(configured)}")
            if data.get("id"):
                return str(data["id"])
        except Exception:
            pass
        return configured

    teams = cast(Any, request_fn("GET", "users/me/teams"))
    if isinstance(teams, list):
        if len(teams) == 1 and teams[0].get("id"):
            return str(teams[0]["id"])
        if len(teams) > 1:
            raise ValueError(
                "Bot belongs to multiple Mattermost teams; pass team=... or set "
                f"{TEAM_ENV} in the profile .env for ~channel-name targets."
            )
    raise ValueError(
        "Could not infer Mattermost team for ~channel-name target; pass team=... "
        f"or set {TEAM_ENV}."
    )


def _resolve_channel_id(
    kind: str,
    value: str,
    request_fn: Callable[..., Dict[str, Any]],
    *,
    team: str | None = None,
) -> Tuple[str, str]:
    if kind == "channel_id":
        return value.strip(), "channel_id"
    if kind == "channel_name":
        team_id = _resolve_team_id(team, request_fn)
        channel_name = _normalise_channel_name(value)
        data = request_fn(
            "GET",
            f"teams/{_quote(team_id)}/channels/name/{_quote(channel_name)}",
        )
        channel_id = str(data.get("id") or "")
        if not channel_id:
            raise ValueError(f"Mattermost channel not found: ~{channel_name}")
        return channel_id, f"~{channel_name}"
    user_id = _resolve_user_id(kind, value, request_fn)
    if not user_id:
        raise ValueError(f"Mattermost user not found for {kind}: {value}")
    me = request_fn("GET", "users/me")
    bot_user_id = str(me.get("id") or "")
    if not bot_user_id:
        raise ValueError("Could not resolve Mattermost bot user id via /users/me")
    dm = request_fn("POST", "channels/direct", json_body=[bot_user_id, user_id])
    channel_id = str(dm.get("id") or "")
    if not channel_id:
        raise ValueError("Mattermost did not return a DM channel id")
    return channel_id, f"@{value.lstrip('@')}" if kind == "username" else kind


def _send_authorized(
    *,
    target: str,
    message: str,
    passphrase: str,
    target_type: str = "auto",
    team: str | None = None,
    request_fn: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    if request_fn is None:
        request_fn = _request
    if not _get_base_url() or not _get_token():
        return {"error": "MATTERMOST_URL and MATTERMOST_TOKEN must be set"}
    if not os.getenv(PASSPHRASE_ENV, ""):
        return {"error": f"{PASSPHRASE_ENV} must be set in the profile .env"}
    if not _verify_passphrase(passphrase):
        return {"error": "Invalid Mattermost authorized-send passphrase"}
    if not target or not target.strip():
        return {"error": "target is required"}
    if not message or not message.strip():
        return {"error": "message is required"}

    kind, value = _classify_target(target, target_type)
    if kind not in {"username", "email", "user_id", "channel_id", "channel_name"}:
        return {"error": f"Unsupported target_type: {target_type}"}

    channel_id, resolved_target = _resolve_channel_id(kind, value, request_fn, team=team)
    post = request_fn(
        "POST",
        "posts",
        json_body={"channel_id": channel_id, "message": message},
    )
    message_id = str(post.get("id") or "")
    if not message_id:
        return {"error": "Mattermost did not return a post id"}
    return {
        "success": True,
        "platform": "mattermost",
        "target_type": kind,
        "target": resolved_target,
        "channel_id": channel_id,
        "message_id": message_id,
    }


def handle_mattermost_authorized_send(args: Dict[str, Any], **_: Any) -> str:
    try:
        result = _send_authorized(
            target=str(args.get("target") or ""),
            message=str(args.get("message") or ""),
            passphrase=str(args.get("passphrase") or ""),
            target_type=str(args.get("target_type") or "auto"),
            team=args.get("team") or None,
        )
        return _json(result)
    except Exception as exc:  # noqa: BLE001 - tool must return JSON errors
        return _err(str(exc))


def register(ctx) -> None:
    ctx.register_tool(
        name=TOOL_NAME,
        toolset="mattermost_authorized_send",
        schema=MATTERMOST_AUTHORIZED_SEND_SCHEMA,
        handler=handle_mattermost_authorized_send,
        check_fn=_check_requirements,
        requires_env=["MATTERMOST_URL", "MATTERMOST_TOKEN", PASSPHRASE_ENV],
        description="Authorized Mattermost sender for @users and ~channels",
        emoji="💬",
    )
