# honcho — Honcho as a memory backend

Honcho memory for LUMIN, as a `memory` plugin: what the agent saves with the
`memory` tool and recalls from the learned digest is also kept in, and read
from, Honcho. It replaces the `kind = "honcho"` backend that was built
into LUMIN. Facts you already have at Honcho are untouched: the plugin
calls the same API. Python 3 standard library only.

Setup:
1. `lumin plugin install honcho`
2. `lumin plugin enable honcho --allow-env HONCHO_API_KEY` (add the other variables
   below you use)
3. Remove the `[[memory.backend]]` block with `kind = "honcho"` from your config.

| Variable | Meaning |
|---|---|
| `HONCHO_API_KEY` | The API key (sent as `Authorization`). |
| `HONCHO_NAMESPACE` | the Honcho workspace (the session is `<namespace>-memory`, the peer `user`); default `lumin`. |
| `HONCHO_BASE_URL` | The service address. Default https://api.honcho.dev. |
| `HONCHO_DIALECTIC` | `1` puts the dialectic answer first in recall. |

The old `[[memory.backend]]` fields map as follows: `api_key_env` is the variable
you enable above (it must be named `HONCHO_API_KEY`), `base_url` is `HONCHO_BASE_URL`, `project` is `HONCHO_NAMESPACE`, `dialectic` is `HONCHO_DIALECTIC`.
An active profile no longer changes the namespace: set `HONCHO_NAMESPACE` to
`lumin-<profile>` if you used one.

Set `HONCHO_DIALECTIC=1` to put Honcho's answer about the user first in every recall (one model call on Honcho's side each time). Forget is not offered: Honcho has no per-fact delete, so `forget` answers with an error that says so.

It reaches `api.honcho.dev` and no other host: the manifest's `[egress].hosts` is the whole allowlist, and a request to any other host gets a 403 from the plugin's own proxy. To use a self-hosted instance, set `HONCHO_BASE_URL` and list that host in `hosts`.

## Develop

`python3 -m unittest test_plugin` in this directory: the tests run the plugin
against a local fake of the service, with no network. `lumin_memory.py` and
`lumin_rpc.py` are copies of `plugins/_lib` (`plugins/sync-lib.sh` refreshes
them).
