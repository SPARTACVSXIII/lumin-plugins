# zalouser

LUMIN channel plugin for a personal Zalo account. It is built on the
unofficial [`zca-js`](https://www.npmjs.com/package/zca-js) library (pinned to
2.2.0 in `package.json`). `plugin.py` starts `node sidecar.mjs` and bridges its
line-delimited JSON to the channel protocol. Text only.

Requirements: Node.js >= 18 on PATH (or `ZALOUSER_NODE`). If Node is missing,
`initialize` fails with a clear error.

Setup:
1. `lumin plugin install gh:SPARTACVSXIII/lumin-plugins/plugins/zalouser`
2. In the installed plugin directory run `npm install` to fetch zca-js.
3. Export a logged-in session (e.g. from zca-js `loginQR`) to a JSON file
   `{"imei": "...", "cookie": [...], "userAgent": "..."}`.
4. `lumin plugin enable zalouser`

Env:
- `ZALOUSER_CREDENTIALS`: required path to the session JSON.
- `ZALOUSER_NODE`: optional path to the node binary.

Targets: `user:<id>` (or a bare id) for DMs, `group:<id>` for groups.
Automating a personal account may break Zalo's terms; use at your own risk.
`mock_zca.mjs` is a test double used only by `test_plugin.py`.
