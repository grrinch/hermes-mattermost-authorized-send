# INSTALL.md

This file is intentionally agent-friendly. It describes how to download, install, configure, and verify the `mattermost-authorized-send` Hermes Agent plugin.

## What this plugin does

`mattermost-authorized-send` adds two Hermes tool names for the same sender: `send_mattermost_message` and `mattermost_authorized_send`.

Prefer `send_mattermost_message` in new prompts and automations. `mattermost_authorized_send` remains available for compatibility.

The tool sends outbound Mattermost messages via Mattermost REST API v4 after the caller supplies a passphrase matching `MATTERMOST_AUTHORIZED_SEND_PASSPHRASE` from the Hermes profile `.env`.

It is not the Mattermost gateway itself. It assumes a working Mattermost bot/gateway setup already exists.

## Prerequisites

- Linux host with a Hermes Agent installation that provides `agent.secret_scope.get_secret_str`.
- A Hermes profile where plugins are supported.
- A working Mattermost bot/gateway setup:
  - reachable `MATTERMOST_URL`, for example `https://mattermost.example.com`;
  - bot/user token in `MATTERMOST_TOKEN`;
  - bot can post in the target Mattermost instance;
  - bot is a member of target channels if channel sends are needed;
  - bot can create/open DMs if `@username`, `email`, or `user_id` sends are needed.
- Python 3.11+ for running tests.
- `pytest` only if you want to run the test suite.

## Download

Choose one of these installation layouts.

### Option A: user-global clone shared by profiles

```bash
mkdir -p ~/.hermes/plugins
git clone https://github.com/grrinch/hermes-mattermost-authorized-send.git ~/.hermes/plugins/mattermost-authorized-send
mkdir -p ~/.hermes/profiles/<profile>/plugins
ln -s ~/.hermes/plugins/mattermost-authorized-send \
  ~/.hermes/profiles/<profile>/plugins/mattermost-authorized-send
```

Use this when several profiles should use one shared checkout.

### Option B: profile-local clone

```bash
mkdir -p ~/.hermes/profiles/<profile>/plugins
git clone https://github.com/grrinch/hermes-mattermost-authorized-send.git \
  ~/.hermes/profiles/<profile>/plugins/mattermost-authorized-send
```

Use this when one profile owns its own copy.

## Configure `.env`

Edit the target Hermes profile `.env`. On a shared gateway, keep each bot's settings in its own profile, not in the default profile:

```bash
MATTERMOST_URL=https://mattermost.example.com
MATTERMOST_TOKEN=your-mattermost-bot-or-user-token
MATTERMOST_AUTHORIZED_SEND_PASSPHRASE=choose-a-confirmation-phrase

# Optional: required for ~channel-name sends when the bot belongs to multiple teams.
MATTERMOST_AUTHORIZED_SEND_TEAM=my-team-name-or-id
```

### Important: the passphrase is not a secret password

`MATTERMOST_AUTHORIZED_SEND_PASSPHRASE` is a lightweight authorization/confirmation phrase for the tool. It is not a high-security secret and must not be reused from any real password.

Why: the caller has to provide the passphrase to the LLM in the prompt/tool arguments. Depending on your model/provider setup, that text may be sent upstream to the LLM provider and may appear in provider-side processing/logging. Treat it like a revocable confirmation code, not like a credential.

## Enable the plugin

```bash
hermes -p <profile> plugins enable mattermost-authorized-send
```

If Hermes is running through the gateway, restart the relevant profile gateway after enabling or changing `.env`:

```bash
hermes -p <profile> gateway restart
```

If a gateway process refuses to restart itself from inside a gateway-handled session, perform the restart from a normal shell on the host.

## Verify discovery

From the plugin directory, run the tests in a Python environment that can import Hermes Agent and `pytest`:

```bash
PYTHONPATH="$HOME/.hermes/hermes-agent${PYTHONPATH:+:$PYTHONPATH}" python -m pytest tests -q
```

Then verify Hermes can discover the tool:

```bash
HERMES_HOME=~/.hermes/profiles/<profile> \
PYTHONPATH=~/.hermes/hermes-agent \
python - <<'PY'
from hermes_cli.plugins import _ensure_plugins_discovered
from tools.registry import registry
m = _ensure_plugins_discovered(force=True)
entry = registry.get_entry('send_mattermost_message')
compat_entry = registry.get_entry('mattermost_authorized_send')
print('plugin_loaded=', 'mattermost-authorized-send' in m._plugins)
print('preferred_tool_registered=', bool(entry))
print('compat_tool_registered=', bool(compat_entry))
print('requirements_ok=', entry.check_fn() if entry and entry.check_fn else None)
PY
```

Expected output:

```text
plugin_loaded= True
preferred_tool_registered= True
compat_tool_registered= True
requirements_ok= True
```

If `requirements_ok` is `False`, check `MATTERMOST_URL`, `MATTERMOST_TOKEN`, and `MATTERMOST_AUTHORIZED_SEND_PASSPHRASE` in the profile `.env`, then restart the session/gateway.

## Minimal live smoke test

Only run a live send when the human operator explicitly approves the target and content.

Example tool arguments:

```json
{
  "target": "@someuser",
  "message": "Smoke test from Hermes mattermost-authorized-send.",
  "passphrase": "choose-a-confirmation-phrase"
}
```

A successful tool response contains `success: true`, `platform: mattermost`, a `channel_id`, and a `message_id`.

## Agent safety notes

- Do not send Mattermost messages unless the operator explicitly asks for that send and provides/approves the passphrase.
- Do not treat the passphrase as a secret password.
- Do not print or log `MATTERMOST_TOKEN`.
- Do not push or publish the repository unless the operator explicitly asks for that external action.
- If a live send fails, inspect and report the error; do not retry a mutating send until you have verified whether the previous send created a post.
