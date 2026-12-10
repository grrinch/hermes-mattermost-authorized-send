# Changelog

All notable changes to `mattermost-authorized-send` will be documented here.

## 0.1.3 - 2026-12-10

### Fixed

- Make `mattermost_authorized_send` and `send_mattermost_message` available in new sessions on a shared Hermes gateway. The plugin reads the Mattermost URL, API token, passphrase, and optional team from the active profile instead of the shared process environment.
- Keep standalone gateway support and passphrase validation. A routed profile with missing settings cannot use the launch profile's credentials.

## 0.1.0 - 2026-08-11

Initial public-ready release.

- Registers Hermes tool `mattermost_authorized_send`.
- Supports Mattermost targets: `@username`, `~channel-name`, email, user ID, channel ID, and explicit channel name.
- Sends via Mattermost REST API v4 without patching Hermes core or the bundled Mattermost platform plugin.
- Adds passphrase-gated outbound sending using `MATTERMOST_AUTHORIZED_SEND_PASSPHRASE`.
- Adds unit tests for authorization, DM resolution, channel resolution, and JSON error handling.
- Documents installation, prerequisites, passphrase model, architecture, license, and support/no-liability policy.
