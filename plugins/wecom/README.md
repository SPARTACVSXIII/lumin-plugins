# wecom — LUMIN channel plugin

Bridges a WeCom (企业微信) **AI bot** (智能机器人) to `lumin serve` over
its long-lived websocket (`wss://openws.work.weixin.qq.com`). This mode needs
no public URL and no AES, so the plugin uses only the Python stdlib. The HTTP
callback mode needs AES-256-CBC (WXBizMsgCrypt), which the stdlib lacks, so
this plugin doesn't use it.

Setup:
1. In the WeCom admin console create an AI bot and choose the **API / long
   connection** mode. Copy the Bot ID and Secret.
2. `lumin plugin install gh:SPARTACVSXIII/lumin-plugins/plugins/wecom && lumin plugin enable wecom`

Env:
- `WECOM_BOT_ID`, `WECOM_SECRET`: required.
- `WECOM_WEBSOCKET_URL`: optional override.
- `LUMIN_PLUGIN_WECOM_ALLOW`: comma-separated user ids (`*` = all).

Group chats accept only passive replies, which are keyed to the last inbound
message. DMs can also be sent proactively.
