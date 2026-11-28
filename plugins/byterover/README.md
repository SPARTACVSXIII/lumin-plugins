# byterover — ByteRover as a memory backend

ByteRover memory for LUMIN, as a `memory` plugin: what the agent saves with the
`memory` tool and recalls from the learned digest is also kept in, and read
from, ByteRover. It replaces the `kind = "byterover"` backend that was built
into LUMIN. Facts you already have at ByteRover are untouched: the plugin
calls the same API. Python 3 standard library only.

Setup:
1. `lumin plugin install byterover`
2. `lumin plugin enable byterover --allow-env BYTEROVER_API_KEY` (add the other variables
   below you use)
3. Remove the `[[memory.backend]]` block with `kind = "byterover"` from your config.

| Variable | Meaning |
|---|---|
| `BYTEROVER_API_KEY` | The API key (sent as `Authorization`). |
| `BYTEROVER_BASE_URL` | The service address (required). |

The old `[[memory.backend]]` fields map as follows: `api_key_env` is the variable
you enable above (it must be named `BYTEROVER_API_KEY`), `base_url` is `BYTEROVER_BASE_URL`.
ByteRover has no fixed address: set `BYTEROVER_BASE_URL`. A recall returns the context tree's one synthesized answer as a single hit. `forget` is not supported and `recent` returns nothing.

It reaches `localhost` and no other host (the proxy opens a loopback address only when the host is listed by name). For another address, set `BYTEROVER_BASE_URL` and list that host in `[egress].hosts`.

## Develop

`python3 -m unittest test_plugin` in this directory: the tests run the plugin
against a local fake of the service, with no network. `lumin_memory.py` and
`lumin_rpc.py` are copies of `plugins/_lib` (`plugins/sync-lib.sh` refreshes
them).
