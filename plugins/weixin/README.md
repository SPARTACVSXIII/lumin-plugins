# weixin — LUMIN channel plugin

Bridges a personal-WeChat bot on Tencent's **iLink bot API**
(`https://ilinkai.weixin.qq.com`) to `lumin serve`. Inbound messages
arrive by long-polling `ilink/bot/getupdates`, and replies go out through
`ilink/bot/sendmessage`, echoing the peer's latest `context_token`.

Setup:
1. Get a bot token by logging in once with the iLink QR flow
   (`ilink/bot/get_bot_qrcode` then `get_qrcode_status`). Keep the
   `bot_token` and the `ilink_bot_id` from the confirmed reply.
2. `lumin plugin install gh:SPARTACVSXIII/lumin-plugins/plugins/weixin && lumin plugin enable weixin`

Env:
- `WEIXIN_TOKEN` (bot_token), `WEIXIN_ACCOUNT_ID` (ilink_bot_id): required.
- `WEIXIN_BASE_URL`: optional, e.g. a redirect host from login.
- `LUMIN_PLUGIN_WEIXIN_ALLOW`: comma-separated user ids (`*` = all).

A user must write to the bot first, because replies need their context token.
