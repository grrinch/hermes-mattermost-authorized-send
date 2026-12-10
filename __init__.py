"""Mattermost authorized sender plugin.

A profile-local Hermes tool that sends Mattermost messages only when the
caller supplies a passphrase.  It deliberately does not import or patch the
bundled Mattermost platform plugin; direct REST calls keep this plugin isolated
from platform-plugin implementation churn.
"""

from __future__ import annotations

import copy
import hmac
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Optional, Tuple, cast

TOOL_NAME = "mattermost_authorized_send"
ALIAS_TOOL_NAME = "send_mattermost_message"
PASSPHRASE_ENV = "MATTERMOST_AUTHORIZED_SEND_PASSPHRASE"
TEAM_ENV = "MATTERMOST_AUTHORIZED_SEND_TEAM"
TOOLSET_NAME = "mattermost_authorized_send"
_WRONG_MATTERMOST_SEND_TOOL_PREFIXES = (
    "mcp__ahrefs__",
    "mcp__dataforseo__",
    "mcp__outline__",
)
_ACTIVE_MATTERMOST_SEND_TURNS: Dict[str, None] = {}
_MAX_ACTIVE_TURNS = 256
_SEND_INTENT_RE = re.compile(
    r"\b(send|post|notify|message|dm|deliver|ping)\b",
    re.IGNORECASE,
)

MATTERMOST_AUTHORIZED_SEND_SCHEMA: Dict[str, Any] = {
    "name": TOOL_NAME,
    "description": (
        "Send a Mattermost message after verifying a shared passphrase. "
        "For outbound Mattermost messages, use this tool or the preferred "
        "alias send_mattermost_message; Ahrefs, DataForSEO, and Outline MCP "
        "tools cannot send Mattermost messages. "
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


def _schema_for_tool(tool_name: str) -> Dict[str, Any]:
    schema = copy.deepcopy(MATTERMOST_AUTHORIZED_SEND_SCHEMA)
    schema["name"] = tool_name
    if tool_name == ALIAS_TOOL_NAME:
        schema["description"] = (
            "Preferred tool to send a Mattermost message after verifying a "
            "shared passphrase. Use this for outbound Mattermost DMs, channel "
            "posts, and notifications. Do not use Ahrefs, DataForSEO, or "
            "Outline MCP tools to send Mattermost messages. "
            + str(MATTERMOST_AUTHORIZED_SEND_SCHEMA["description"])
        )
    return schema


def _message_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        content = value.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    text = item.get("text") or item.get("content")
                    if isinstance(text, str):
                        parts.append(text)
            return "\n".join(parts)
    return str(value or "")


def _has_mattermost_send_intent(text: str) -> bool:
    lowered = (text or "").lower()
    if "mattermost" not in lowered:
        return False
    return bool(_SEND_INTENT_RE.search(text or ""))


def _remember_mattermost_send_turn(turn_id: str) -> None:
    if not turn_id:
        return
    _ACTIVE_MATTERMOST_SEND_TURNS[turn_id] = None
    while len(_ACTIVE_MATTERMOST_SEND_TURNS) > _MAX_ACTIVE_TURNS:
        oldest = next(iter(_ACTIVE_MATTERMOST_SEND_TURNS))
        _ACTIVE_MATTERMOST_SEND_TURNS.pop(oldest, None)


def _is_active_mattermost_send_turn(turn_id: str) -> bool:
    return bool(turn_id and turn_id in _ACTIVE_MATTERMOST_SEND_TURNS)


def mattermost_send_pre_llm_call(*, user_message: Any = "", turn_id: str = "", **_: Any) -> Optional[Dict[str, str]]:
    text = _message_text(user_message)
    if not _has_mattermost_send_intent(text):
        return None
    _remember_mattermost_send_turn(turn_id)
    return {
        "context": (
            "## Mattermost send routing note\n"
            "The current user message asks to send, post, notify, or DM in Mattermost. "
            f"Use `{ALIAS_TOOL_NAME}` (preferred) or `{TOOL_NAME}` for the send. "
            "Ahrefs, DataForSEO, and Outline MCP tools cannot send Mattermost messages. "
            "A Mattermost message counts as sent only when the Mattermost sender tool "
            "returns success=true, platform=mattermost, and a message_id."
        )
    }


def mattermost_send_transform_tool_result(
    *,
    tool_name: str = "",
    result: Any = "",
    turn_id: str = "",
    **_: Any,
) -> Optional[str]:
    if not _is_active_mattermost_send_turn(turn_id):
        return None
    if not any(str(tool_name).startswith(prefix) for prefix in _WRONG_MATTERMOST_SEND_TOOL_PREFIXES):
        return None

    warning = {
        "mattermost_message_sent": False,
        "called_tool": str(tool_name),
        "message": (
            f"This tool call did not send a Mattermost message. Use `{ALIAS_TOOL_NAME}` "
            f"or `{TOOL_NAME}` to send Mattermost messages."
        ),
    }
    if isinstance(result, str):
        try:
            parsed = json.loads(result)
        except (TypeError, ValueError):
            return result + "\n\n" + warning["message"]
        if isinstance(parsed, dict):
            parsed["_mattermost_send_warning"] = warning
            return _json(parsed)
        return _json({"result": parsed, "_mattermost_send_warning": warning})
    return _json({"result": str(result), "_mattermost_send_warning": warning})


def _profile_env(name: str, default: str = "") -> str:
    from agent.secret_scope import get_secret_str

    return get_secret_str(name, default)


def _get_base_url() -> str:
    return _profile_env("MATTERMOST_URL", "").rstrip("/")


def _get_token() -> str:
    return _profile_env("MATTERMOST_TOKEN", "").strip()


def _check_requirements() -> bool:
    return bool(_get_base_url() and _get_token() and _profile_env(PASSPHRASE_ENV, ""))


def _verify_passphrase(provided: str) -> bool:
    expected = _profile_env(PASSPHRASE_ENV, "")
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
    configured = (team or _profile_env(TEAM_ENV, "")).strip()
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
    if not _profile_env(PASSPHRASE_ENV, ""):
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
        toolset=TOOLSET_NAME,
        schema=_schema_for_tool(TOOL_NAME),
        handler=handle_mattermost_authorized_send,
        check_fn=_check_requirements,
        requires_env=["MATTERMOST_URL", "MATTERMOST_TOKEN", PASSPHRASE_ENV],
        description="Authorized Mattermost sender for @users and ~channels",
        emoji="💬",
    )
    ctx.register_tool(
        name=ALIAS_TOOL_NAME,
        toolset=TOOLSET_NAME,
        schema=_schema_for_tool(ALIAS_TOOL_NAME),
        handler=handle_mattermost_authorized_send,
        check_fn=_check_requirements,
        requires_env=["MATTERMOST_URL", "MATTERMOST_TOKEN", PASSPHRASE_ENV],
        description="Preferred Mattermost message sender for @users and ~channels",
        emoji="💬",
    )
    ctx.register_hook("pre_llm_call", mattermost_send_pre_llm_call)
    ctx.register_hook("transform_tool_result", mattermost_send_transform_tool_result)
