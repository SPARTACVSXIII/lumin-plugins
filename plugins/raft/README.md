# raft — LUMIN channel plugin

Bridges **Raft** agent messaging to `lumin serve`. The plugin starts
`raft --profile $RAFT_PROFILE agent bridge --wake-adapter wake-channel` and
serves its loopback wake endpoint (`127.0.0.1:<port>/wake`). The endpoint is
guarded by a per-run `x-raft-bridge-token`. Wake hints contain no message
content. Each new hint (deduplicated by event id) starts one turn in the `raft`
chat, and the agent then reads and answers messages with the `raft` CLI.

Setup:
1. Install the `raft` CLI and log in:
   `raft agent login --server <url> --agent <id> --profile-slug <slug>`.
2. `lumin plugin install gh:SPARTACVSXIII/lumin-plugins/plugins/raft && lumin plugin enable raft`
3. Set `LUMIN_PLUGIN_RAFT_ALLOW=raft`, since the wake sender id is `raft`.

Env:
- `RAFT_PROFILE`: required.
- `RAFT_BIN`: default `raft`.
- `RAFT_BRIDGE_PORT`: default random.

The plugin's sandbox must allow running the `raft` binary.
