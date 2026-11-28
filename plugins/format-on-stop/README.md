# format-on-stop — format what the agent changed, when it stops

Remembers the files the agent's `edit` and `write` calls touched during a
turn, and when the turn ends runs the project's formatter over exactly those
files. It never runs git and never commits: files are rewritten in place, and
only when the formatter changed them. Python 3 standard library only; it makes
no network calls.

Setup:
1. `lumin plugin install format-on-stop && lumin plugin enable format-on-stop`
2. Install it for your user, not the project (it needs `sandbox = false`, see
   below).

Formatters, by file extension, used when they are installed:

|files|formatter|
|---|---|
|`.rs`|`rustfmt`, with the edition of the nearest `Cargo.toml`|
|`.py`|`ruff format`, else `black`|
|`.go`|`gofmt`|
|`.js .jsx .mjs .cjs .ts .tsx .json .css .scss .html .vue`|the project's `node_modules/.bin/prettier`, or `prettier` on PATH when the project has a Prettier config|

Anything else is left alone. To choose your own, write
`.lumin/format-on-stop.json` in the project:

```json
{"formatters": {".rs": ["rustfmt", "--edition", "2024"],
                ".md": ["prettier", "--stdin-filepath", "{file}"],
                ".py": null}}
```

A formatter is a filter: it reads the file on stdin and writes the formatted
file on stdout (`{file}` in an argument is the file's path). `null` turns an
extension off.

What you see:
- A formatted file is rewritten, and the plugin logs `format-on-stop: formatted
  a.rs, b.rs`.
- A file the formatter cannot parse is left untouched, and the stop is blocked
  once with the formatter's message, so the agent can fix the syntax error. On
  the next stop it only logs.
- Only files inside the workspace are touched. Files changed some other way
  (a `bash` command, say) are not tracked. A run that would pass 8 seconds
  stops early, so the hook answers within the host's 10 second deadline.

## Why it runs unsandboxed

Formatting rewrites files in the project, and the plugin sandbox only lets a
plugin write in its own directories. The manifest therefore sets
`sandbox = false`, which LUMIN honours for a user-scope plugin only and
logs. The plugin starts only the formatters above (or the ones your config
names) and never git.

## Develop

`python3 -m unittest test_plugin` in this directory (two tests need `rustfmt`
and skip without it). `lumin_rpc.py` is a copy of
`plugins/_lib/lumin_rpc.py` (`plugins/sync-lib.sh` refreshes it).
