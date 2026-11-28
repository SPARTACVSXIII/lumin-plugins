# supermemory — Supermemory as a memory backend

Supermemory memory for LUMIN, as a `memory` plugin: what the agent saves with the
`memory` tool and recalls from the learned digest is also kept in, and read
from, Supermemory. It replaces the `kind = "supermemory"` backend that was built
into LUMIN. Facts you already have at Supermemory are untouched: the plugin
calls the same API. Python 3 standard library only.

Setup:
1. `lumin plugin install supermemory`
2. `lumin plugin enable supermemory --allow-env SUPERMEMORY_API_KEY` (add the other variables
   below you use)
3. Remove the `[[memory.backend]]` block with `kind = "supermemory"` from your config.

| Variable | Meaning |
|---|---|
| `SUPERMEMORY_API_KEY` | The API key (sent as `Authorization`). |
| `SUPERMEMORY_NAMESPACE` | the Supermemory container tag; default `lumin`. |
| `SUPERMEMORY_BASE_URL` | The service address. Default https://api.supermemory.ai. |

The old `[[memory.backend]]` fields map as follows: `api_key_env` is the variable
you enable above (it must be named `SUPERMEMORY_API_KEY`), `base_url` is `SUPERMEMORY_BASE_URL`, `project` is `SUPERMEMORY_NAMESPACE`.
An active profile no longer changes the namespace: set `SUPERMEMORY_NAMESPACE` to
`lumin-<profile>` if you used one.

Forget lists the newest facts and sends the ids of those that literally contain the term to `forget-matching`; it never uses the service's agentic query mode.

It reaches `api.supermemory.ai` and no other host: the manifest's `[egress].hosts` is the whole allowlist, and a request to any other host gets a 403 from the plugin's own proxy. To use a self-hosted instance, set `SUPERMEMORY_BASE_URL` and list that host in `hosts`.

## Develop

`python3 -m unittest test_plugin` in this directory: the tests run the plugin
against a local fake of the service, with no network. `lumin_memory.py` and
`lumin_rpc.py` are copies of `plugins/_lib` (`plugins/sync-lib.sh` refreshes
them).
