# test-runner — run the tests, get the failures as data

One tool, `run_tests`, that runs `cargo test`, `cargo nextest` or `npm test`
in a project and returns what failed as JSON: test name, file, line and
message. The agent gets a list to work through instead of a screen of
output to read. Python 3 standard library only; it makes no network calls.

Setup:
1. `lumin plugin install test-runner && lumin plugin enable test-runner`
2. Install it for your user, not the project. It needs `sandbox = false`
   (see below), which only a user-scope plugin may have.

The tool (the model finds it with `tool_search`; its name is
`plugin__test-runner__run_tests`):

|argument|meaning|
|---|---|
|`dir`|project directory; default: the session's workspace|
|`runner`|`auto` (default), `cargo`, `nextest` or `npm`. `auto`: a `Cargo.toml` means nextest if it is installed, else `cargo test`; otherwise a `package.json` with a `test` script means `npm test`|
|`filter`|only tests matching this name (`cargo test <filter>`, `npm test -- <filter>`)|
|`package`|`cargo -p <package>`, or `npm -w <workspace>`|
|`timeout_secs`|kill the run after this long; default 600|

The result, in `content`:

```json
{"runner": "cargo", "command": "cargo test --no-fail-fast", "exit_code": 101,
 "timed_out": false, "passed": 1, "failed": 3, "truncated_failures": 0,
 "failures": [{"name": "tests::wrong_sum", "file": "src/lib.rs", "line": 11,
               "message": "assertion `left == right` failed: sum is off\nleft: 3\nright: 4"}]}
```

- The call is an error (`is_error`) when the run exits non-zero or times out;
  a green run is not.
- Compile errors come back as failures named `(build)` with the compiler's
  file and line.
- Output no parser understands (another npm test runner, say) comes back as
  `output_tail`, the last 40 lines, so a red run always says why.
- Parsed formats: libtest (`cargo test`, doc tests included), nextest, and for
  npm the node test runner (spec and TAP), Jest and Vitest. At most 50
  failures are listed; `truncated_failures` counts the rest.
- Paths under `dir` are made relative to it.

## Why it runs unsandboxed

A test run writes in the project (`target/`, `node_modules/.cache`, fixtures),
and the plugin sandbox only lets a plugin write in its own directories. The
manifest therefore sets `sandbox = false`, which LUMIN honours for a
user-scope plugin only and logs. Read the plugin before enabling it: it is one
file, `plugin.py`, and starts only the runners above.

## Develop

`python3 -m unittest test_plugin` in this directory. The fixtures are real
`cargo test`, nextest and `node --test` output; the Jest and Vitest ones are
written by hand in those tools' format. `lumin_rpc.py` is a copy of
`plugins/_lib/lumin_rpc.py` (`plugins/sync-lib.sh` refreshes it).
