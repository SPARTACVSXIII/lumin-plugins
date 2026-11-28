# yuanbao — LUMIN channel plugin

Bridges a **Tencent Yuanbao** (元宝) bot to `lumin serve`. The plugin signs
in through `sign-token` (HMAC-SHA256), opens `wss://bot-wss.yuanbao.tencent.com`,
and exchanges `ConnMsg` protobuf frames. Those frames (auth-bind, ping, push +
ack, `send_c2c_message`, `send_group_message`) are hand-encoded with a minimal
varint / length-delimited encoder, so only the stdlib is needed.

Setup:
1. Create a bot on the Yuanbao open platform and copy its App ID and App Secret.
2. `lumin plugin install gh:SPARTACVSXIII/lumin-plugins/plugins/yuanbao && lumin plugin enable yuanbao`

Env:
- `YUANBAO_APP_ID`, `YUANBAO_APP_SECRET`: required.
- `YUANBAO_BOT_ID`: optional; sign-token returns it.
- `YUANBAO_WS_URL`, `YUANBAO_API_DOMAIN`: optional overrides.
- `LUMIN_PLUGIN_YUANBAO_ALLOW`: comma-separated account ids (`*` = all).

Chats are `c2c:<account>` or `group:<group_code>`. Text only. In groups the bot
answers every message it receives; it does not filter on @mentions.
