# mem0 — Mem0 as a memory backend

Mem0 memory for LUMIN, as a `memory` plugin: what the agent saves with the
`memory` tool and recalls from the learned digest is also kept in, and read
from, Mem0. It replaces the `kind = "mem0"` backend that was built
into LUMIN. Facts you already have at Mem0 are untouched: the plugin
calls the same API. Python 3 standard library only.

Setup:
1. `lumin plugin install mem0`
2. `lumin plugin enable mem0 --allow-env MEM0_API_KEY` (add the other variables
   below you use)
3. Remove the `[[memory.backend]]` block with `kind = "mem0"` from your config.

| Variable | Meaning |
|---|---|
| `MEM0_API_KEY` | The API key (sent as `Authorization`; Mem0 takes `Token <key>`). |
| `MEM0_NAMESPACE` | the Mem0 `user_id`; default `lumin`. |
| `MEM0_BASE_URL` | The service address. Default https://api.mem0.ai. |

The old `[[memory.backend]]` fields map as follows: `api_key_env` is the variable
you enable above (it must be named `MEM0_API_KEY`), `base_url` is `MEM0_BASE_URL`, `project` is `MEM0_NAMESPACE`.
An active profile no longer changes the namespace: set `MEM0_NAMESPACE` to
`lumin-<profile>` if you used one.

Forget lists the facts that match the term by keyword and deletes only those that literally contain it (case-insensitive), never a semantic neighbour.

It reaches `api.mem0.ai` and no other host: the manifest's `[egress].hosts` is the whole allowlist, and a request to any other host gets a 403 from the plugin's own proxy. To use a self-hosted instance, set `MEM0_BASE_URL` and list that host in `hosts`.

## Develop

`python3 -m unittest test_plugin` in this directory: the tests run the plugin
against a local fake of the service, with no network. `lumin_memory.py` and
`lumin_rpc.py` are copies of `plugins/_lib` (`plugins/sync-lib.sh` refreshes
them).
