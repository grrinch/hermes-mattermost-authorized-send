# mattermost-authorized-send

Profile-local Hermes plugin for `rafal-private` that lets Hermes send Mattermost messages only when the caller supplies a shared passphrase.

## Why this exists

This plugin is intentionally separate from Hermes core and from the bundled `mattermost-platform` transport plugin:

- no patches to `/home/claw/.hermes/hermes-agent/`;
- no imports from `plugins.platforms.mattermost.adapter`;
- only uses public Hermes plugin API: `ctx.register_tool(...)`;
- talks directly to Mattermost REST API v4;
- has tests inside this plugin repo.

That makes it update-safe: Hermes and the bundled Mattermost platform plugin can update without being blocked by this plugin, and this plugin's tests should catch API/contract drift.

## Tool

`mattermost_authorized_send`

Parameters:

- `target` — recipient/channel selector. Supports:
  - `@username` → DM by Mattermost username
  - `~channel-name` → channel by name in a team
  - raw `username` with `target_type=username`
  - raw email with `target_type=email`
  - raw Mattermost user ID with `target_type=user_id`
  - raw Mattermost channel ID with `target_type=channel_id`
  - raw channel name with `target_type=channel_name`
- `message` — message text
- `passphrase` — must match `.env` value
- `target_type` — optional; defaults to `auto`
- `team` — optional Mattermost team name or team id for `~channel-name` lookup

## Environment

Required in the profile `.env`:

```bash
MATTERMOST_URL=https://mattermost.example.com
MATTERMOST_TOKEN=...
MATTERMOST_AUTHORIZED_SEND_PASSPHRASE=...
```

Optional:

```bash
# Used when target is ~channel-name and no tool-level team is passed.
MATTERMOST_AUTHORIZED_SEND_TEAM=my-team-name-or-id
```

If no team is configured and the bot belongs to exactly one Mattermost team, the plugin uses that team automatically. If the bot belongs to multiple teams, the plugin refuses `~channel-name` sends and asks for `team` or `MATTERMOST_AUTHORIZED_SEND_TEAM`.

## Local tests

From this plugin directory:

```bash
PYTHONPATH=/home/claw/.hermes/hermes-agent python -m pytest tests -q
```
