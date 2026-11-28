# todo-file — `/todo-file`, a checklist in the project's TODO.md

A slash command to jot down, list and tick off work items in `TODO.md` at the
workspace root, from the prompt, without leaving the session. Python 3
standard library only; it makes no network calls.

Setup:
1. `lumin plugin install todo-file && lumin plugin enable todo-file`
2. Install it for your user, not the project (it needs `sandbox = false`, see
   below).

```
/todo-file fix the flaky login test     adds "- [ ] fix the flaky login test"
/todo-file add list the failing tests   same, when the text starts with a command word
/todo-file list                         the open items, numbered
/todo-file done 2                       ticks off open item 2 ("- [x] ...")
```

It also runs outside a session: `lumin plugin run todo-file todo-file list`.

- `TODO.md` is created with a `# TODO` heading when missing. An item that is
  already open is not added twice. Any other text in the file stays as it is.
- An item is one line of up to 500 characters.
- A `TODO.md` that is a symlink leading out of the workspace is refused.

## Why it runs unsandboxed

The command writes `TODO.md` in the project, and the plugin sandbox only lets
a plugin write in its own directories. The manifest therefore sets
`sandbox = false`, which LUMIN honours for a user-scope plugin only and
logs. The plugin touches `TODO.md` and nothing else.

## Develop

`python3 -m unittest test_plugin` in this directory. `lumin_rpc.py` is a
copy of `plugins/_lib/lumin_rpc.py` (`plugins/sync-lib.sh` refreshes it).
