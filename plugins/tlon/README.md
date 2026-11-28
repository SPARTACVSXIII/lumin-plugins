# tlon — LUMIN channel plugin

Bridges a **Tlon / Urbit** ship to `lumin serve` through Eyre's HTTP API.
It logs in with the ship's `+code`, opens a channel, subscribes to `chat`
`/v3` (DMs) and `channels` `/v2` (group channel posts), reads the SSE
stream, and replies with `chat-dm-action` / `channel-action-1` pokes.

Setup:
1. Run the bot's ship (hosted or local) and read its code with `+code` in the dojo.
2. `lumin plugin install gh:SPARTACVSXIII/lumin-plugins/plugins/tlon && lumin plugin enable tlon`
3. Add the ship's host to the plugin's `[egress] hosts` if it isn't a
   `*.tlon.network` or local address.

Env:
- `TLON_URL`: e.g. `https://sampel-palnet.tlon.network`.
- `TLON_CODE`: required.
- `TLON_SHIP`: default is the first host label.
- `LUMIN_PLUGIN_TLON_ALLOW`: comma-separated `~ship` names (`*` = all).

DM chats are `~ship`. Channel chats are nests (`chat/~host/name`); thread
replies keep their parent post id.
