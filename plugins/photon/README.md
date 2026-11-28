# photon

LUMIN channel plugin for iMessage through Photon's managed Spectrum cloud.
`plugin.py` starts `node sidecar.mjs`, which uses
[`spectrum-ts`](https://www.npmjs.com/package/spectrum-ts) (pinned to 12.7.0 in
`package.json`) and bridges inbound text messages and outbound sends to the
channel protocol. Text only.

Requirements: Node.js >= 18 on PATH (or `PHOTON_NODE`). If Node is missing,
`initialize` fails with a clear error.

Setup:
1. Create a project at https://app.photon.codes and copy its Spectrum project id and secret.
2. `lumin plugin install gh:SPARTACVSXIII/lumin-plugins/plugins/photon`
3. In the installed plugin directory run `npm install`.
4. `lumin plugin enable photon`

Env:
- `PHOTON_PROJECT_ID`: required.
- `PHOTON_PROJECT_SECRET`: required.
- `PHOTON_NODE`: optional path to the node binary.

Targets: a Spectrum space id (as delivered on inbound messages) or an E.164
phone number such as `+15551234567` (opens a DM).
`mock_spectrum.mjs` is a test double used only by `test_plugin.py`.
