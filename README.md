# mattermost-authorized-send

Standalone Hermes Agent plugin for passphrase-gated outbound Mattermost messages.

Built by [Rad Paluszak](https://paluszak.me/) and [NON.agency](https://non.agency/) for Hermes Agent workflows that need controlled outbound Mattermost sends without Hermes core changes.

## Bottom Line Up Front

`mattermost-authorized-send` adds two Hermes Agent tool names for the same sender: `send_mattermost_message` and `mattermost_authorized_send`.

It lets Hermes initiate outbound Mattermost conversations or send messages to Mattermost users/channels when — and only when — the caller supplies a configured passphrase. It is useful when a Hermes profile already has Mattermost connectivity for receiving messages, but you also want a controlled way for the agent to start a DM, message a channel, or continue an operational workflow from outside an existing inbound Mattermost thread.

This plugin is deliberately standalone:

- it does **not** patch Hermes core;
- it does **not** patch or import the bundled Mattermost gateway/platform plugin;
- it talks directly to Mattermost REST API v4;
- it can live as a normal Git repository under `~/.hermes/plugins/` or a profile-local `plugins/` directory.

## Status

- Version: `0.1.3`
- Hermes APIs used: `ctx.register_tool(...)` and `agent.secret_scope.get_secret_str(...)`
- No extra third-party runtime dependencies beyond Hermes Agent
- Test dependency: `pytest`
- License: BSD 3-Clause, with attribution to Rad Paluszak and NON.agency

## What this is not

This is **not** a Mattermost gateway. Hermes still needs a working Mattermost setup if you want inbound Mattermost messages handled by Hermes.

This is **not** a high-security access-control system. The passphrase is a practical confirmation gate for an LLM tool, not a secret password vault.

## Prerequisites

Before installing this plugin, you need:

1. **Hermes Agent installed** on Linux with plugin support and `agent.secret_scope.get_secret_str`.
2. **A Hermes profile** that will load the plugin.
3. **A working Mattermost bot/gateway foundation**, including:
   - `MATTERMOST_URL` pointing at a reachable Mattermost server;
   - `MATTERMOST_TOKEN` for a bot/user that may call Mattermost REST API v4;
   - permission for that bot/user to post in the channels you want to target;
   - membership in target channels for channel sends;
   - ability to open/create DMs for `@username`, email, or user-ID sends.
4. **Python 3.11+** for tests/development.
5. **`pytest`** if you want to run the included unit tests.

If your Mattermost gateway is not already configured and working, configure that first. This plugin only adds an outbound sending tool.

## Installation

This README contains the quick path. For a more detailed, copy-paste-friendly installation guide, see [`INSTALL.md`](INSTALL.md). If you are an AI agent or automation system working with this repository, read [`AGENTS.md`](AGENTS.md) first.

Choose one layout.

### Option A: shared user-global checkout

Good when multiple Hermes profiles should use the same plugin repository.

```bash
mkdir -p ~/.hermes/plugins
git clone https://github.com/grrinch/hermes-mattermost-authorized-send.git ~/.hermes/plugins/mattermost-authorized-send

mkdir -p ~/.hermes/profiles/<profile>/plugins
ln -s ~/.hermes/plugins/mattermost-authorized-send \
  ~/.hermes/profiles/<profile>/plugins/mattermost-authorized-send

hermes -p <profile> plugins enable mattermost-authorized-send
```

### Option B: profile-local checkout

Good when a single Hermes profile owns the plugin copy.

```bash
mkdir -p ~/.hermes/profiles/<profile>/plugins
git clone https://github.com/grrinch/hermes-mattermost-authorized-send.git \
  ~/.hermes/profiles/<profile>/plugins/mattermost-authorized-send

hermes -p <profile> plugins enable mattermost-authorized-send
```

After enabling or changing `.env`, restart the relevant Hermes session/gateway:

```bash
hermes -p <profile> gateway restart
```

If you are running from inside the same gateway-managed chat and Hermes refuses to restart itself, run the restart from a normal shell on the host.

## Configuration

Set these in the target Hermes profile `.env` file. On a shared gateway, the plugin reads the active profile's settings. Do not copy the bot token to the default profile to make it visible to the shared process.

```bash
MATTERMOST_URL=https://mattermost.example.com
MATTERMOST_TOKEN=your-mattermost-bot-or-user-token
MATTERMOST_AUTHORIZED_SEND_PASSPHRASE=choose-a-confirmation-phrase
```

Optional:

```bash
# Used for ~channel-name lookups when no tool-level `team` argument is passed.
MATTERMOST_AUTHORIZED_SEND_TEAM=my-team-name-or-id
```

If no team is configured and the bot belongs to exactly one Mattermost team, the plugin uses that team automatically. If the bot belongs to multiple teams, `~channel-name` sends are refused until you pass `team` in the tool call or set `MATTERMOST_AUTHORIZED_SEND_TEAM`.

### About `MATTERMOST_AUTHORIZED_SEND_PASSPHRASE`

`MATTERMOST_AUTHORIZED_SEND_PASSPHRASE` is a lightweight authorization/confirmation phrase. It is **not** a secret password and should not be reused from any real credential.

Why this matters:

- the human or calling workflow must provide the passphrase to the LLM/tool call;
- that means the passphrase can appear in prompt text and tool-call arguments;
- depending on your model/provider setup, it may be sent upstream to the LLM provider;
- it may be visible in operational logs or provider-side processing.

Use it like a revocable confirmation phrase, not like a bank password. If it leaks or feels overused, rotate it by changing `.env` and restarting the profile/gateway.

## Usage

The plugin registers these Hermes tools:

```text
send_mattermost_message
mattermost_authorized_send
```

Prefer `send_mattermost_message` in new prompts and automations. `mattermost_authorized_send` remains available for compatibility.

### Tool parameters

| Parameter | Required | Description |
|---|---:|---|
| `target` | Yes | Recipient/channel selector. Supports shorthand and explicit target types. |
| `message` | Yes | Mattermost message text. |
| `passphrase` | Yes | Must match `MATTERMOST_AUTHORIZED_SEND_PASSPHRASE`. |
| `target_type` | No | Defaults to `auto`. One of `auto`, `username`, `email`, `user_id`, `channel_id`, `channel_name`. |
| `team` | No | Mattermost team name or team ID for channel-name lookup. Overrides `MATTERMOST_AUTHORIZED_SEND_TEAM`. |

### Target formats

| Target | Meaning |
|---|---|
| `@username` | Resolve Mattermost user by username, open/create a DM channel, send DM. |
| `~channel-name` | Resolve channel by name in the configured/provided team, send channel message. |
| `person@example.com` | Resolve user by email, open/create DM, send DM. |
| raw user ID + `target_type=user_id` | Open/create DM to that Mattermost user ID. |
| raw channel ID + `target_type=channel_id` | Send directly to that Mattermost channel ID. |
| raw channel name + `target_type=channel_name` | Resolve channel by name using `team` or `MATTERMOST_AUTHORIZED_SEND_TEAM`. |

### Example prompts

In normal use, the human does not write JSON. The human asks Hermes to send something and includes the confirmation phrase. Hermes then maps the request to the `send_mattermost_message` tool call, or to the compatible `mattermost_authorized_send` tool call.

Use prompts like these:

```text
Send a Mattermost DM to @radpaluszak: "I published the plugin README. Can you review it?" Passphrase: choose-a-confirmation-phrase
```

```text
Post this to ~town-square on the core-team Mattermost team: "Deploy window starts in 15 minutes. Please pause non-critical releases." Passphrase: choose-a-confirmation-phrase
```

```text
Send a Mattermost message to channel ID abc123channelid: "Smoke test from Hermes mattermost-authorized-send." Use target_type=channel_id. Passphrase: choose-a-confirmation-phrase
```

```text
DM person@example.com on Mattermost: "Can you send me the final copy for the launch note?" Passphrase: choose-a-confirmation-phrase
```

```text
Send a Mattermost DM to @opslead saying that the incident summary is ready for review. Passphrase: choose-a-confirmation-phrase
```

The exact wording is flexible. What matters is that the prompt contains enough information for Hermes to identify the target, message, optional team/target type, and passphrase.

### Example tool call payloads

These are the JSON payloads Hermes produces internally when it calls the tool. They are useful for debugging, tests, or direct tool invocation.

DM by username:

```json
{
  "target": "@radpaluszak",
  "message": "Hello from Hermes.",
  "passphrase": "choose-a-confirmation-phrase"
}
```

Channel by name:

```json
{
  "target": "~town-square",
  "message": "Operational update from Hermes.",
  "passphrase": "choose-a-confirmation-phrase",
  "team": "core-team"
}
```

Direct channel ID:

```json
{
  "target": "abc123channelid",
  "target_type": "channel_id",
  "message": "Message using an explicit Mattermost channel ID.",
  "passphrase": "choose-a-confirmation-phrase"
}
```

### Successful response shape

```json
{
  "success": true,
  "platform": "mattermost",
  "target_type": "username",
  "target": "@radpaluszak",
  "channel_id": "...",
  "message_id": "..."
}
```

Errors are returned as JSON:

```json
{
  "error": "Invalid Mattermost authorized-send passphrase"
}
```

## How it works

At Hermes startup/plugin discovery time, `register(ctx)` calls `ctx.register_tool(...)` and registers `send_mattermost_message` and `mattermost_authorized_send` in the `mattermost_authorized_send` toolset.

The plugin also registers scoped routing hooks. When a user prompt asks Hermes to send, post, notify, DM, deliver, or ping via Mattermost, the plugin adds a short current-turn routing note that says to use the Mattermost sender tool and not unrelated Ahrefs, DataForSEO, or Outline MCP tools. If one of those unrelated MCP tools is still called during that send intent, the plugin preserves the original tool result and adds a warning that no Mattermost message was sent.

The tool appears only when its requirement check passes:

- `MATTERMOST_URL` is set;
- `MATTERMOST_TOKEN` is set;
- `MATTERMOST_AUTHORIZED_SEND_PASSPHRASE` is set.

When the tool runs:

1. It checks that Mattermost URL/token and the passphrase env var exist.
2. It compares the supplied passphrase to `MATTERMOST_AUTHORIZED_SEND_PASSPHRASE` with `hmac.compare_digest`.
3. It refuses empty targets and empty messages.
4. It classifies the target:
   - `@name` → username;
   - `~name` → channel name;
   - email-looking string → email;
   - otherwise default fallback → channel ID.
5. For user targets, it resolves the user (`/users/username/{name}` or `/users/email/{email}`), resolves the bot (`/users/me`), opens/creates a DM (`/channels/direct`), and posts (`/posts`).
6. For channel-name targets, it resolves a team (`MATTERMOST_AUTHORIZED_SEND_TEAM`, `team`, or the bot's only team), resolves channel by name, and posts.
7. For channel-ID targets, it posts directly to `/posts`.

The plugin uses the Hermes profile API for settings and the Python standard library (`urllib.request`, `json`, `hmac`) for the send. It does not import the bundled Mattermost platform adapter.

## Verify locally

From the plugin repository, run the tests in a Python environment that can import Hermes Agent and `pytest`:

```bash
PYTHONPATH="$HOME/.hermes/hermes-agent${PYTHONPATH:+:$PYTHONPATH}" python -m pytest tests -q
```

To verify plugin discovery against a Hermes profile:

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

Expected:

```text
plugin_loaded= True
preferred_tool_registered= True
compat_tool_registered= True
requirements_ok= True
```

If requirements are not OK, inspect the target profile `.env` and restart the Hermes session/gateway.

## Operational safety

- Do not use this plugin to bypass human approval policies. Sending messages to other people or channels may still require approval in your operating environment.
- Do not reuse any real password as the passphrase.
- Do not log or commit `MATTERMOST_TOKEN`.
- Before retrying a failed send, verify whether Mattermost created a post; retries can duplicate messages.
- Use `@username` and `~channel-name` for human-readable targets; use raw IDs only when you have verified them.

## Support, warranty, and liability

This software is provided **as-is**, without warranty of any kind.

Rad Paluszak, NON.agency, and contributors are not responsible for misconfiguration, failed sends, duplicate sends, leaked passphrases, Mattermost permission issues, provider-side logging, data loss, downtime, business interruption, or any other damages arising from use of this plugin.

Bug reports and fixes may be handled when time allows, at the maintainers' own discretion and on their own schedule. There is no SLA, no guaranteed support window, and no obligation to provide fixes for any particular deployment.

## Author

- Rad Paluszak: [paluszak.me](https://paluszak.me/)
- LinkedIn: [Rad Paluszak](https://uk.linkedin.com/in/radpaluszak/pl)
- NON.agency: [non.agency](https://non.agency/)

## License

BSD 3-Clause License.

You may use, copy, modify, and redistribute this software, including modified versions, provided you preserve the required copyright/license attribution to:

- Rad Paluszak — https://paluszak.me/
- NON.agency — https://non.agency/

See [`LICENSE`](LICENSE) for the full license text.
