# dingtalk — LUMIN channel plugin

Bridges a DingTalk enterprise-internal bot to `lumin serve` using
**Stream Mode**, an outbound websocket, so you don't need a public URL.

Setup:
1. In the DingTalk developer console create an app, add a **Robot**, and set
   its message receiving mode to **Stream**.
2. Copy the app's Client ID (AppKey) and Client Secret (AppSecret).
3. `lumin plugin install gh:SPARTACVSXIII/lumin-plugins/plugins/dingtalk && lumin plugin enable dingtalk`

Env:
- `DINGTALK_CLIENT_ID`, `DINGTALK_CLIENT_SECRET`: required.
- `LUMIN_PLUGIN_DINGTALK_ALLOW`: comma-separated staff ids (`*` = all).

Replies go to the message's `sessionWebhook`. A conversation can be answered
only after a user has written in it, and only while that webhook is still valid.
