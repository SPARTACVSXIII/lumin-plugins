# buzz

LUMIN channel plugin for Buzz, a Nostr relay chat. The plugin connects to the
relay over WebSocket. It answers NIP-42 `AUTH` challenges with a signed
kind-22242 event, subscribes to kind-9 chat events tagged `h` for the
configured channels, and publishes replies as signed kind-9 events. Inbound
events are signature-checked and deduplicated. BIP-340 Schnorr signing over
secp256k1 is pure-Python stdlib code, tested against the BIP-340 vectors.
Text only.

Setup:
1. Generate or reuse a Nostr key for the bot and make it a member of the channels.
2. `lumin plugin install gh:SPARTACVSXIII/lumin-plugins/plugins/buzz && lumin plugin enable buzz`

Env:
- `BUZZ_RELAY_URL`: required, e.g. `wss://relay.buzz.example`.
- `BUZZ_PRIVATE_KEY`: required, 64-char hex or `nsec1...`.
- `BUZZ_CHANNELS`: optional comma-separated channel ids (the `h` tag). Empty means every kind-9 event the relay sends.
- `BUZZ_AUTH_TAG`: optional extra JSON tag (e.g. `["auth","<token>"]`) added to the NIP-42 auth event.

Targets: the channel id. Pass a thread to reply under a root event (`e` tag, marker `root`).
Egress is `*` because the relay host is user-configured; narrow `[egress] hosts` to your relay.
