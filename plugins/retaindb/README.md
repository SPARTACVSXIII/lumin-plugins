# retaindb — RetainDB as a memory backend

RetainDB memory for LUMIN, as a `memory` plugin: what the agent saves with the
`memory` tool and recalls from the learned digest is also kept in, and read
from, RetainDB. It replaces the `kind = "retaindb"` backend that was built
into LUMIN. Facts you already have at RetainDB are untouched: the plugin
calls the same API. Python 3 standard library only.

Setup:
1. `lumin plugin install retaindb`
2. `lumin plugin enable retaindb --allow-env RETAINDB_API_KEY` (add the other variables
   below you use)
3. Remove the `[[memory.backend]]` block with `kind = "retaindb"` from your config.

| Variable | Meaning |
|---|---|
| `RETAINDB_API_KEY` | The API key (sent as `Authorization`, and as `x-api-key`). |
| `RETAINDB_NAMESPACE` | the RetainDB project; default `lumin`. |
| `RETAINDB_BASE_URL` | The service address. Default https://api.retaindb.com. |

The old `[[memory.backend]]` fields map as follows: `api_key_env` is the variable
you enable above (it must be named `RETAINDB_API_KEY`), `base_url` is `RETAINDB_BASE_URL`, `project` is `RETAINDB_NAMESPACE`.
An active profile no longer changes the namespace: set `RETAINDB_NAMESPACE` to
`lumin-<profile>` if you used one.

Recall includes writes that are still pending. Forget searches for the term and deletes the facts that literally contain it. `recent` returns nothing.

It reaches `api.retaindb.com` and no other host: the manifest's `[egress].hosts` is the whole allowlist, and a request to any other host gets a 403 from the plugin's own proxy. To use a self-hosted instance, set `RETAINDB_BASE_URL` and list that host in `hosts`.

## Develop

`python3 -m unittest test_plugin` in this directory: the tests run the plugin
against a local fake of the service, with no network. `lumin_memory.py` and
`lumin_rpc.py` are copies of `plugins/_lib` (`plugins/sync-lib.sh` refreshes
them).
