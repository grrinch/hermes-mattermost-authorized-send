# AGENTS.md

Instructions for AI agents working with this repository.

## Repository purpose

This repository contains `mattermost-authorized-send`, a standalone Hermes Agent plugin that registers the preferred `send_mattermost_message` tool and the compatible `mattermost_authorized_send` tool. Both names send outbound Mattermost messages through Mattermost REST API v4 after a passphrase check.

## Install this plugin for a Hermes profile

1. Clone it into either a shared user plugin directory or a specific profile plugin directory:

   ```bash
   mkdir -p ~/.hermes/plugins
   git clone https://github.com/grrinch/hermes-mattermost-authorized-send.git ~/.hermes/plugins/mattermost-authorized-send
   mkdir -p ~/.hermes/profiles/<profile>/plugins
   ln -s ~/.hermes/plugins/mattermost-authorized-send \
     ~/.hermes/profiles/<profile>/plugins/mattermost-authorized-send
   ```

   Or profile-local:

   ```bash
   mkdir -p ~/.hermes/profiles/<profile>/plugins
   git clone https://github.com/grrinch/hermes-mattermost-authorized-send.git \
     ~/.hermes/profiles/<profile>/plugins/mattermost-authorized-send
   ```

2. Configure the target profile `.env`:

   ```bash
   MATTERMOST_URL=https://mattermost.example.com
   MATTERMOST_TOKEN=your-mattermost-bot-or-user-token
   MATTERMOST_AUTHORIZED_SEND_PASSPHRASE=choose-a-confirmation-phrase
   MATTERMOST_AUTHORIZED_SEND_TEAM=my-team-name-or-id  # optional
   ```

3. Enable and restart:

   ```bash
   hermes -p <profile> plugins enable mattermost-authorized-send
   hermes -p <profile> gateway restart
   ```

4. Verify:

   ```bash
   python -m pytest tests -q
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

## Passphrase model

`MATTERMOST_AUTHORIZED_SEND_PASSPHRASE` is not a secret password. It is a lightweight confirmation phrase. The caller must provide it to the LLM/tool call, so it may be sent upstream to the configured LLM provider. Never reuse a real password or credential as this passphrase.

## Development workflow

- Keep the plugin standalone. Do not patch Hermes core and do not import the bundled Mattermost platform adapter internals.
- Keep runtime dependencies stdlib-only unless there is a strong reason to add one.
- Run tests after changing code:

  ```bash
  python -m pytest tests -q
  ```

- Do not commit secrets or profile `.env` files.
- Do not perform live Mattermost sends without explicit operator approval for the target and message.
- Do not publish, push, or change repository remotes without explicit operator approval.

## Support and liability language

Documentation must retain the project policy: software is provided as-is, authors are not liable for failures or damages, and fixes/support are handled only in the authors' own time and at their own discretion.
