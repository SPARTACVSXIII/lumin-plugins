# hindsight — Hindsight as a memory backend

Hindsight memory for LUMIN, as a `memory` plugin: what the agent saves with the
`memory` tool and recalls from the learned digest is also kept in, and read
from, Hindsight. It replaces the `kind = "hindsight"` backend that was built
into LUMIN. Facts you already have at Hindsight are untouched: the plugin
calls the same API. Python 3 standard library only.

Setup:
1. `lumin plugin install hindsight`
2. `lumin plugin enable hindsight --allow-env HINDSIGHT_API_KEY` (add the other variables
   below you use)
3. Remove the `[[memory.backend]]` block with `kind = "hindsight"` from your config.

| Variable | Meaning |
|---|---|
| `HINDSIGHT_API_KEY` | The API key (sent as `Authorization`). |
| `HINDSIGHT_NAMESPACE` | the Hindsight bank; default `lumin`. |
| `HINDSIGHT_BASE_URL` | The service address. Default http://localhost:8888. |

The old `[[memory.backend]]` fields map as follows: `api_key_env` is the variable
you enable above (it must be named `HINDSIGHT_API_KEY`), `base_url` is `HINDSIGHT_BASE_URL`, `project` is `HINDSIGHT_NAMESPACE`.
An active profile no longer changes the namespace: set `HINDSIGHT_NAMESPACE` to
`lumin-<profile>` if you used one.

Hindsight is usually self-hosted (`hindsight-api` on `http://localhost:8888`, the default). Forget invalidates the facts that literally contain the term.

It reaches `localhost` and no other host (the proxy opens a loopback address only when the host is listed by name). For another address, set `HINDSIGHT_BASE_URL` and list that host in `[egress].hosts`.

## Develop

`python3 -m unittest test_plugin` in this directory: the tests run the plugin
against a local fake of the service, with no network. `lumin_memory.py` and
`lumin_rpc.py` are copies of `plugins/_lib` (`plugins/sync-lib.sh` refreshes
them).
