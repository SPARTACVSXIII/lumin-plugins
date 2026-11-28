# qq — LUMIN channel plugin

Bridges an official **QQ Bot** (QQ 开放平台机器人) to `lumin serve`.
Events arrive over the bot gateway websocket, and replies go through the REST
API (`api.sgroup.qq.com`) as passive replies keyed to the inbound `msg_id`.

Setup:
1. Create a bot at https://q.qq.com and copy its AppID and AppSecret.
   Enable C2C/group @ messages and/or guild @ messages.
2. `lumin plugin install gh:SPARTACVSXIII/lumin-plugins/plugins/qq && lumin plugin enable qq`

Env:
- `QQ_APP_ID`, `QQ_CLIENT_SECRET`: required.
- `LUMIN_PLUGIN_QQ_ALLOW`: comma-separated openids (`*` = all).

Chat ids are prefixed by kind (`c2c:`, `group:`, `channel:`, `dm:`).
Plain text only (`msg_type` 0).
