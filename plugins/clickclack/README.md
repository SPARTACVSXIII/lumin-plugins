# clickclack

LUMIN channel plugin for ClickClack. The plugin polls
`GET /api/realtime/events` for one workspace, re-fetches each
`message.created` / `thread.reply_created` message, and posts replies through
the REST API with a bearer bot token. Edits are supported. Text (markdown) only.

Setup:
1. Create a bot user in ClickClack and copy its API token and the workspace id.
2. `lumin plugin install gh:SPARTACVSXIII/lumin-plugins/plugins/clickclack && lumin plugin enable clickclack`

Env:
- `CLICKCLACK_BASE_URL`: required, e.g. `https://clickclack.example.com`.
- `CLICKCLACK_TOKEN`: required bot token.
- `CLICKCLACK_WORKSPACE`: required workspace id.

Targets: `channel:<id>`, `dm:<conversation id>`, `thread:<root message id>`, or a bare channel id.
Egress is `*` because ClickClack is self-hosted; narrow `[egress] hosts` to your server.
