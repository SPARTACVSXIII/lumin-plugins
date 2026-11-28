# simplex — LUMIN channel plugin

Bridges **SimpleX Chat** to `lumin serve` through a local `simplex-chat`
daemon running in websocket server mode.

Setup:
1. Install the simplex-chat CLI, create the bot profile, then run
   `simplex-chat -p 5225` (keep it running, e.g. under a service manager).
2. Share the bot's contact address (`/address` in the CLI).
3. `lumin plugin install gh:SPARTACVSXIII/lumin-plugins/plugins/simplex && lumin plugin enable simplex`

Env:
- `SIMPLEX_WS_URL`: default `ws://127.0.0.1:5225`.
- `SIMPLEX_AUTO_ACCEPT`: `1` (default) accepts contact requests automatically.
- `LUMIN_PLUGIN_SIMPLEX_ALLOW`: comma-separated contact/member ids (`*` = all).

Chats are addressed by id: `@<contactId>` for DMs, `#<groupId>` for groups.
