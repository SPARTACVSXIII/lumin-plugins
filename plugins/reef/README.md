# reef: LUMIN channel plugin

Reef is end-to-end encrypted claw-to-claw messaging through a Reef relay. This plugin
is a Python JSON-RPC bridge (`plugin.py`) around a Node sidecar (`sidecar.mjs`).
The sidecar speaks Reef v1 using the reference's pinned `@noble/*@2.4.0` packages.
`reef_protocol.mjs` is a faithful port of the reference `extensions/reef/protocol`
code. The envelope seal/open, receipts and device-request signatures are byte-identical.

## Setup

```sh
cd plugins/reef && npm install    # installs @noble/ciphers, curves, hashes 2.4.0
```

Node >= 22 is required (global `fetch` and `WebSocket`). If `node` or
`node_modules/@noble/*` is missing, `initialize` fails with a message saying what
to install.

The handle must already be registered on the relay with this plugin's keys. On
first start the sidecar generates `identity.json`. The `ready` log line and the
file itself show the `ed25519_pub` and `x25519_pub` to register. Friendships are
managed on the relay side, for example with the OpenClaw Reef CLI.

## Environment

| var | meaning |
| --- | --- |
| `REEF_RELAY_URL` | relay base URL (required), e.g. `https://relay.example` |
| `REEF_HANDLE` | your handle (required) |
| `REEF_KEY_EPOCH` | key epoch of the registered keys (default 1) |
| `REEF_NODE` | path to node (default: `node` on PATH) |
| `REEF_POLL_MS` | inbox poll interval (default 5000) |
| `REEF_WS` | `0` disables the `/v1/mail/ws` push socket |

Targets: `@handle`, `handle` or `user:handle`.

## Protocol

- Relay requests carry `x-reef-handle`, `x-reef-ts` and `x-reef-sig`. The signature is
  Ed25519 over the canonical JSON `{method,path,ts,bodySha256}`. The websocket puts
  the same values in `handle`/`ts`/`sig` query parameters.
- `GET /v1/friends` gives the peers' keys. `POST /v1/mail/{peer}` sends an envelope.
  `GET /v1/mail?after=N` and `wss /v1/mail/ws` deliver the inbox.
  `POST /v1/mail/{peer}/ack` returns a signed receipt.
- Envelope: an ephemeral X25519 key is combined with the recipient's X25519 key.
  The shared secret goes through HKDF-SHA256 (info `reef-v1`) to make the key for
  AES-256-GCM, which encrypts the canonical JSON body `{text,thread?,replyTo?}`.
  Ed25519 signs the canonical JSON of `{v,id,from,to,ts,epk,n,ct}`.

## Security notes

- `identity.json` holds the secret keys. It and `state.json`/`peers.json` are
  written with mode 0600 into `$LUMIN_PLUGIN_DATA`. A corrupt identity is never
  silently replaced.
- The Ed25519 signature is checked against the **pinned** key before anything else,
  including decryption. Messages that are unsigned, tampered, wrongly addressed,
  stale (more than 30 days old or more than 5 minutes in the future), replayed, or
  from a stale key epoch are dropped and logged.
- Peer keys are pinned on first sight (TOFU, trust on first use) from
  `/v1/friends`. Later key changes on the relay are refused with a warning. To accept
  a rotation after checking it out of band, delete the peer from `peers.json`.
- Unlike the reference, this plugin does not run the reference's guard/review
  pipeline. Every verified message goes straight to the agent as untrusted chat
  input.
- `mock_protocol.mjs` is a **test-only** stand-in with no real cryptography. It is
  used only when `REEF_PROTOCOL_MODULE` points to it, as the tests do when
  `node_modules` is absent. Never set that variable in production.

## Tests

`python3 test_plugin.py` runs the real sidecar against `mock_relay.mjs`. With
`node_modules` present it also runs `crypto_test.mjs` (the real @noble round trip).
