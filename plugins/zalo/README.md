# zalo — LUMIN channel plugin

Bridges a **Zalo Bot** (https://bot.zaloplatforms.com) to `lumin serve`.
It long-polls `getUpdates` (no public URL needed) and replies with
`sendMessage`. Text only.

Setup:
1. Create a bot in the Zalo Bot platform and copy its token.
   Remove any webhook first, because polling and webhooks are mutually
   exclusive.
2. `lumin plugin install gh:SPARTACVSXIII/lumin-plugins/plugins/zalo && lumin plugin enable zalo`

Env:
- `ZALO_BOT_TOKEN`: required.
- `ZALO_API_URL`: optional API base override.
- `LUMIN_PLUGIN_ZALO_ALLOW`: comma-separated Zalo user ids (`*` = all).

Messages over 2000 characters are split by the host.
