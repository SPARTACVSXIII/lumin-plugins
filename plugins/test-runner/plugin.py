#!/usr/bin/env python3
"""test-runner: one tool, `run_tests`, that runs `cargo test`, `cargo
nextest` or `npm test` in a project and returns the failures as data:
test name, file:line and message. Python 3 stdlib only, no network.

The runners print for people, so each has a parser over its text output:
libtest (cargo test), nextest, and for npm the node test runner (spec and
TAP), Jest and Vitest. Output no parser understands comes back as a tail
of the raw output, so a failure is never hidden."""
import json
import os
import re
import shutil
import signal
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_rpc as rpc  # noqa: E402

NAME = "test-runner"
VERSION = "0.1.0"
DEFAULT_TIMEOUT = 600
MAX_FAILURES = 50
MAX_MESSAGE = 1500
TAIL_LINES = 40
RUNNERS = ("auto", "cargo", "nextest", "npm")

WORKSPACE = [None]  # `initialize.workspace`, when the host sends one

TOOLS = [{
    "name": "run_tests",
    "description": (
        "Run the project's tests (cargo test, cargo nextest or npm test) and "
        "return structured failures: name, file, line, message. Use it instead "
        "of parsing test output by hand."),
    "input_schema": {
        "type": "object",
        "properties": {
            "dir": {"type": "string",
                    "description": "Project directory (default: the session's workspace)"},
            "runner": {"type": "string", "enum": list(RUNNERS),
                       "description": "auto (default): Cargo.toml -> nextest if installed, "
                                      "else cargo test; package.json -> npm test"},
            "filter": {"type": "string", "description": "Only tests matching this name filter"},
            "package": {"type": "string",
                        "description": "cargo: -p <package>; npm: -w <workspace>"},
            "timeout_secs": {"type": "integer",
                             "description": "Kill the run after this long (default 600)"},
        },
    },
}]


class ToolError(Exception):
    """The run could not happen at all (not: the tests failed)."""


# ---- parsing ---------------------------------------------------------------

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
LOCATION = re.compile(r"(?P<file>[^\s()'\"]+?):(?P<line>\d+):(?P<col>\d+)")
PANIC_NEW = re.compile(
    r"thread '(?P<name>.*?)'(?: \(\d+\))? panicked at (?P<file>\S+?):(?P<line>\d+):(?P<col>\d+):?\s*$")
PANIC_OLD = re.compile(
    r"thread '(?P<name>.*?)' panicked at '(?P<msg>.*)', (?P<file>\S+?):(?P<line>\d+):(?P<col>\d+)\s*$")
CARGO_FAILED = re.compile(r"^test (?P<name>.+?) \.\.\. FAILED\s*$")
NEXTEST_FAIL = re.compile(
    r"^\s*(?:FAIL|TIMEOUT|SIGABRT|SIGSEGV|SIGKILL|LEAK-FAIL|EXEC-FAIL)\s+\[\s*[\d.]+s\]\s+"
    r"(?:\(\s*\d+/\d+\)\s+)?(?P<binary>\S+)\s+(?P<name>\S+)\s*$")
DOC_TEST = re.compile(r"^(?P<file>.+?) - .* \(line (?P<line>\d+)\)$")
RUSTC_ERROR = re.compile(r"^error(?:\[E\d+\])?: (?P<msg>.+)$")
RUSTC_AT = re.compile(r"^\s*--> (?P<file>.+?):(?P<line>\d+):(?P<col>\d+)\s*$")
RUSTC_NOISE = ("test failed", "could not compile", "aborting due to", "target failed",
               "targets failed", "test run failed", "no test target", "linking with")


def clean(text):
    return ANSI.sub("", text)


def clip(s, n=MAX_MESSAGE):
    s = s.strip()
    return s if len(s) <= n else s[:n].rstrip() + " ..."


def failure(name, file=None, line=None, message=""):
    return {"name": name, "file": file, "line": int(line) if line else None,
            "message": clip(message)}


def panic_message(lines, i):
    """The panic message after a `panicked at` header on line i: up to the
    first blank line, `note:` line or the next section."""
    out = []
    for raw in lines[i + 1:i + 40]:
        s = raw.strip()
        if (not s or s.startswith("note:") or s.startswith("stack backtrace:")
                or s.startswith("----") or s.startswith("thread '")):
            break
        out.append(s)
    return "\n".join(out)


def libtest_sections(lines):
    """`---- name stdout ----` bodies of cargo test, by test name."""
    sections, cur, body = {}, None, []
    for raw in lines:
        m = re.match(r"^---- (?P<name>.+) (?:stdout|stderr) ----$", raw)
        if m:
            if cur:
                sections[cur] = "\n".join(body).strip()
            cur, body = m.group("name"), []
        elif cur is not None:
            if raw.startswith("failures:"):
                sections[cur] = "\n".join(body).strip()
                cur = None
            else:
                body.append(raw)
    if cur:
        sections[cur] = "\n".join(body).strip()
    return sections


def parse_libtest(text):
    """cargo test and cargo nextest. Returns (failures, passed, failed)."""
    lines = [l.rstrip() for l in clean(text).splitlines()]
    panics = {}  # thread name -> (file, line, message)
    for i, raw in enumerate(lines):
        s = raw.strip()
        m = PANIC_NEW.match(s)
        if m:
            panics.setdefault(m.group("name"),
                              (m.group("file"), m.group("line"), panic_message(lines, i)))
            continue
        m = PANIC_OLD.match(s)
        if m:
            panics.setdefault(m.group("name"), (m.group("file"), m.group("line"), m.group("msg")))
    names = []
    for raw in lines:
        m = CARGO_FAILED.match(raw) or NEXTEST_FAIL.match(raw)
        if m and m.group("name") not in names:
            names.append(m.group("name"))
    sections = libtest_sections(lines)
    out = []
    for name in names:
        file = line = None
        message = ""
        if name in panics:
            file, line, message = panics[name]
        else:
            doc = DOC_TEST.match(name)
            if doc:
                file, line = doc.group("file"), doc.group("line")
            message = sections.get(name, "") or "failed (no panic message in the output)"
            if "panicked at" in message:  # a doc test's own panic line
                m = re.search(r"panicked at (\S+?):(\d+):\d+", message)
                if m and not doc:
                    file, line = m.group(1), m.group(2)
        out.append(failure(name, file, line, message))
    passed = failed = None
    for m in re.finditer(r"test result: \w+\. (\d+) passed; (\d+) failed", "\n".join(lines)):
        passed = (passed or 0) + int(m.group(1))
        failed = (failed or 0) + int(m.group(2))
    m = re.search(r"(\d+) tests? run: (\d+) passed(?: \(\d+ slow\))?, (\d+) failed", "\n".join(lines))
    if m:
        passed, failed = int(m.group(2)), int(m.group(3))
    if not out:
        out = parse_rustc_errors(lines)
    return out, passed, failed


def parse_rustc_errors(lines):
    """Compile errors: the build failed before any test ran."""
    out = []
    for i, raw in enumerate(lines):
        m = RUSTC_ERROR.match(raw)
        if not m or any(n in m.group("msg") for n in RUSTC_NOISE):
            continue
        at = next((RUSTC_AT.match(l) for l in lines[i + 1:i + 4] if RUSTC_AT.match(l)), None)
        out.append(failure("(build)", at.group("file") if at else None,
                           at.group("line") if at else None, m.group("msg")))
    return out


def first_frame(lines):
    """file, line of the first stack frame outside node:internals and
    node_modules."""
    for raw in lines:
        s = raw.strip()
        if not s.startswith("at ") or "node:" in s or "node_modules" in s:
            continue
        m = LOCATION.search(s)
        if m:
            return m.group("file").replace("file://", ""), m.group("line")
    return None, None


def parse_node_spec(text):
    """`node --test` with the spec reporter: the `failing tests:` block."""
    lines = clean(text).splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if "failing tests:" in l)
    except StopIteration:
        return [], None, None
    out, i = [], start + 1
    while i < len(lines):
        m = re.match(r"^test at (?P<file>.+?):(?P<line>\d+):\d+\s*$", lines[i])
        if not m:
            i += 1
            continue
        file, line = m.group("file"), m.group("line")
        i += 1
        if i >= len(lines):
            break
        head = re.match(r"^\s*✖\s+(?P<name>.+?)(?: \([\d.]+m?s\))?\s*$", lines[i])
        if not head:
            continue
        body = []
        i += 1
        while i < len(lines) and not lines[i].startswith("test at "):
            body.append(lines[i])
            i += 1
        msg = []
        for raw in body:
            s = raw.strip()
            if s.startswith("at "):
                break
            if s:
                msg.append(s)
        ffile, fline = first_frame(body)
        out.append(failure(head.group("name"), ffile or file, fline or line, " ".join(msg)))
    return out, *node_counts(lines)


def node_counts(lines):
    passed = failed = None
    for l in lines:
        m = re.match(r"^\s*(?:ℹ|#) (pass|fail) (\d+)\s*$", l)
        if m:
            if m.group(1) == "pass":
                passed = int(m.group(2))
            else:
                failed = int(m.group(2))
    return passed, failed


def parse_tap(text):
    lines = clean(text).splitlines()
    out, i = [], 0
    while i < len(lines):
        m = re.match(r"^\s*not ok \d+ - (?P<name>.+?)(?: # .*)?$", lines[i])
        i += 1
        if not m:
            continue
        body = []
        while i < len(lines) and (lines[i].startswith("  ") or not lines[i].strip()):
            body.append(lines[i])
            i += 1
        file = line = None
        loc = next((re.match(r"^\s+location: '(.+?):(\d+):\d+'\s*$", l) for l in body
                    if re.match(r"^\s+location: ", l)), None)
        if loc:
            file, line = loc.group(1), loc.group(2)
        msg = ""
        for j, l in enumerate(body):
            e = re.match(r"^\s+error: (.*)$", l)
            if not e:
                continue
            val = e.group(1).strip()
            if val.startswith("|"):
                block = []
                for l2 in body[j + 1:]:
                    if re.match(r"^\s{2}\w+:", l2):
                        break
                    block.append(l2.strip())
                msg = " ".join(s for s in block if s)
            else:
                msg = val.strip("'")
            break
        out.append(failure(m.group("name"), file, line, msg))
    return out, *node_counts(lines)


def parse_jest(text):
    lines = clean(text).splitlines()
    out, i = [], 0
    while i < len(lines):
        m = re.match(r"^\s*● (?P<name>.+?)\s*$", lines[i])
        i += 1
        if not m or m.group("name").startswith("Console"):
            continue
        block = []
        while i < len(lines) and not re.match(r"^\s*● ", lines[i]):
            block.append(lines[i])
            i += 1
        msg = []
        for raw in block:
            if not raw.strip() and msg:
                break
            if raw.strip():
                msg.append(raw.strip())
        file, line = first_frame(block)
        out.append(failure(m.group("name"), file, line, " ".join(msg)))
    passed = failed = None
    m = re.search(r"^Tests:\s+(?:(\d+) failed, )?(?:(\d+) skipped, )?(?:(\d+) passed, )?\d+ total",
                  "\n".join(lines), re.M)
    if m:
        failed, passed = int(m.group(1) or 0), int(m.group(3) or 0)
    return out, passed, failed


def parse_vitest(text):
    lines = clean(text).splitlines()
    out, seen = [], set()
    for i, raw in enumerate(lines):
        m = re.match(r"^\s*FAIL\s+(?P<file>\S+?)\s+>\s+(?P<name>.+?)\s*$", raw)
        if not m:
            continue
        name = m.group("name")
        if (m.group("file"), name) in seen:
            continue
        seen.add((m.group("file"), name))
        msg, file, line = "", m.group("file"), None
        for l in lines[i + 1:i + 30]:
            s = l.strip()
            at = re.match(r"^❯\s+(\S+?):(\d+):\d+", s)
            if at:
                file, line = at.group(1), at.group(2)
                break
            if s and not msg and not s.startswith(("FAIL", "⎯")):
                msg = s
        out.append(failure(name, file, line, msg))
    passed = failed = None
    m = re.search(r"^\s*Tests\s+(?:(\d+) failed)?(?: \| )?(?:(\d+) passed)?", "\n".join(lines), re.M)
    if m and (m.group(1) or m.group(2)):
        failed, passed = int(m.group(1) or 0), int(m.group(2) or 0)
    return out, passed, failed


def parse_js(text):
    for parser in (parse_jest, parse_vitest, parse_node_spec, parse_tap):
        found, passed, failed = parser(text)
        if found:
            return found, passed, failed
    return [], None, None


PARSERS = {"cargo": parse_libtest, "nextest": parse_libtest, "npm": parse_js}


def relativize(failures, root):
    """Paths under `root` become relative, so the model can open them."""
    real = os.path.realpath(root)
    for f in failures:
        p = f["file"]
        if p and os.path.isabs(p):
            rp = os.path.realpath(p)
            if rp == real or rp.startswith(real + os.sep):
                f["file"] = os.path.relpath(rp, real)
    return failures


# ---- running ---------------------------------------------------------------

def detect(directory, runner):
    has_cargo = os.path.isfile(os.path.join(directory, "Cargo.toml"))
    pkg = os.path.join(directory, "package.json")
    has_npm = False
    if os.path.isfile(pkg):
        try:
            with open(pkg, encoding="utf-8") as f:
                has_npm = bool(((json.load(f) or {}).get("scripts") or {}).get("test"))
        except (OSError, ValueError):
            has_npm = False
    if runner == "auto":
        if has_cargo:
            return "nextest" if nextest_installed(directory) else "cargo"
        if has_npm:
            return "npm"
        raise ToolError("no Cargo.toml or package.json with a `test` script in %s" % directory)
    if runner in ("cargo", "nextest") and not has_cargo:
        raise ToolError("no Cargo.toml in %s" % directory)
    if runner == "npm" and not has_npm:
        raise ToolError("no package.json with a `test` script in %s" % directory)
    return runner


def nextest_installed(directory):
    if not shutil.which("cargo"):
        return False
    try:
        return subprocess.run(["cargo", "nextest", "--version"], cwd=directory,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def build_command(runner, filter_, package):
    if runner == "cargo":
        cmd = ["cargo", "test", "--no-fail-fast"]
    elif runner == "nextest":
        cmd = ["cargo", "nextest", "run", "--no-fail-fast"]
    else:
        cmd = ["npm", "test"]
        if package:
            cmd += ["-w", package]
        return cmd + (["--", filter_] if filter_ else [])
    if package:
        cmd += ["-p", package]
    return cmd + ([filter_] if filter_ else [])


def execute(cmd, directory, timeout):
    """Run `cmd`; returns (output, exit_code, timed_out). A run that
    outlives `timeout` is killed with its process group."""
    env = dict(os.environ, CARGO_TERM_COLOR="never", NO_COLOR="1", FORCE_COLOR="0")
    try:
        proc = subprocess.Popen(cmd, cwd=directory, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                text=True, errors="replace", env=env, start_new_session=True)
    except OSError as e:
        raise ToolError("cannot run %s: %s" % (cmd[0], e))
    timed_out = False
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        out, _ = proc.communicate()
    return out or "", proc.returncode, timed_out


def tail(text, n=TAIL_LINES):
    lines = clean(text).rstrip().splitlines()
    return "\n".join(lines[-n:])


def run_tests(args, workspace):
    directory = args.get("dir") or workspace
    if not directory:
        raise ToolError("no `dir` given and the host sent no workspace")
    directory = os.path.abspath(os.path.expanduser(directory))
    if not os.path.isdir(directory):
        raise ToolError("%s is not a directory" % directory)
    runner = args.get("runner") or "auto"
    if runner not in RUNNERS:
        raise ToolError("runner must be one of %s" % ", ".join(RUNNERS))
    runner = detect(directory, runner)
    cmd = build_command(runner, args.get("filter"), args.get("package"))
    timeout = int(args.get("timeout_secs") or DEFAULT_TIMEOUT)
    out, code, timed_out = execute(cmd, directory, max(1, timeout))
    failures, passed, failed = PARSERS[runner](out)
    failures = relativize(failures, directory)
    truncated = max(0, len(failures) - MAX_FAILURES)
    result = {
        "runner": runner,
        "command": " ".join(cmd),
        "dir": directory,
        "exit_code": code,
        "timed_out": timed_out,
        "passed": passed,
        "failed": failed if failed is not None else len(failures),
        "failures": failures[:MAX_FAILURES],
        "truncated_failures": truncated,
    }
    ok = code == 0 and not timed_out
    # What no parser understood (or a build that never ran a test) keeps
    # its raw tail: a red run must always say why.
    if not ok and (not failures or all(f["name"] == "(build)" for f in failures)):
        result["output_tail"] = tail(out)
    return {"content": json.dumps(result), "is_error": not ok}


def call_tool(name, args):
    if name != "run_tests":
        raise rpc.RpcError(-32602, "unknown tool: %s" % name)
    try:
        return run_tests(args or {}, WORKSPACE[0])
    except ToolError as e:
        return {"content": str(e), "is_error": True}


def handle(method, params):
    if method == "initialize":
        WORKSPACE[0] = params.get("workspace")
        return {"name": NAME, "version": VERSION,
                "capabilities": params.get("capabilities", []), "tools": TOOLS}
    if method == "tools/call":
        return call_tool(params.get("name"), params.get("arguments") or {})
    if method == "shutdown":
        return None
    raise rpc.RpcError(-32601, "method not found: %s" % method)


if __name__ == "__main__":
    rpc.run(handle)
