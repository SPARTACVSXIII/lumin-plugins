#!/usr/bin/env python3
"""todo-file: the `/todo-file` slash command keeps a checklist in the
project's TODO.md.

    /todo-file <text>        append "- [ ] <text>" (also: add <text>)
    /todo-file list          the open items, numbered
    /todo-file done <n>      tick off open item n

Python 3 stdlib only, no network. It touches TODO.md in the workspace root
and nothing else, and refuses a TODO.md that is a symlink leading out of
the workspace."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_rpc as rpc  # noqa: E402

NAME = "todo-file"
VERSION = "0.1.0"
TODO = "TODO.md"
HEADER = "# TODO\n\n"
MAX_TEXT = 500
OPEN = re.compile(r"^(\s*[-*] )\[ \] (.*)$")

COMMANDS = [{
    "name": "todo-file",
    "description": "Add to, list or tick off the project's TODO.md",
    "usage": "<text> | list | done <n>",
}]

USAGE = ("usage: /todo-file <text>   add an item to TODO.md\n"
         "       /todo-file list     show the open items\n"
         "       /todo-file done <n> tick off open item n")

WORKSPACE = [None]


class Refused(Exception):
    pass


def todo_path(root):
    """TODO.md in `root`; a symlink that leaves `root` is refused."""
    if not root or not os.path.isdir(root):
        raise Refused("no workspace to keep a %s in" % TODO)
    path = os.path.join(root, TODO)
    if os.path.lexists(path):
        real, rroot = os.path.realpath(path), os.path.realpath(root)
        if not real.startswith(rroot + os.sep):
            raise Refused("%s is a symlink out of the workspace; not touching it" % TODO)
        if not os.path.isfile(real):
            raise Refused("%s is not a file" % TODO)
        return real
    return path


def read_lines(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as e:
        raise Refused("cannot read %s: %s" % (TODO, e))


def write_text(path, text):
    tmp = "%s.tmp-%d" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        if os.path.exists(path):
            os.chmod(tmp, os.stat(path).st_mode & 0o7777)
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise Refused("cannot write %s: %s%s" % (TODO, e, " (a project plugin runs "
                      "sandboxed; install this one for the user)" if "ermitted" in str(e) else ""))


def add(root, text):
    text = " ".join(text.split())
    if not text:
        raise Refused(USAGE)
    if len(text) > MAX_TEXT:
        raise Refused("that is %d characters; keep an item under %d" % (len(text), MAX_TEXT))
    path = todo_path(root)
    lines = read_lines(path)
    item = "- [ ] " + text
    if item in (l.rstrip() for l in lines):
        return "already in %s: %s" % (TODO, text)
    if not lines:
        body = HEADER + item + "\n"
    else:
        body = "\n".join(lines) + "\n" + item + "\n"
    write_text(path, body)
    return "added to %s: %s" % (TODO, text)


def open_items(lines):
    return [(i, OPEN.match(l).group(2)) for i, l in enumerate(lines) if OPEN.match(l)]


def listing(root):
    items = open_items(read_lines(todo_path(root)))
    if not items:
        return "nothing open in %s" % TODO
    return "\n".join("%d. %s" % (n, t) for n, (_, t) in enumerate(items, 1))


def done(root, arg):
    if not arg.strip().isdigit():
        raise Refused("usage: /todo-file done <n>  (n from /todo-file list)")
    n = int(arg)
    path = todo_path(root)
    lines = read_lines(path)
    items = open_items(lines)
    if not 1 <= n <= len(items):
        raise Refused("no open item %d (there are %d)" % (n, len(items)))
    i, text = items[n - 1]
    lines[i] = OPEN.sub(r"\1[x] \2", lines[i])
    write_text(path, "\n".join(lines) + "\n")
    return "done: %s" % text


def run_command(name, args):
    if name != "todo-file":
        raise rpc.RpcError(-32602, "unknown command: %s" % name)
    args = (args or "").strip()
    root = WORKSPACE[0]
    word, _, rest = args.partition(" ")
    try:
        if not args:
            return {"output": USAGE}
        if word == "list" and not rest:
            return {"output": listing(root)}
        if word == "done":
            return {"output": done(root, rest)}
        return {"output": add(root, rest if word == "add" else args)}
    except Refused as e:
        return {"output": str(e)}


def handle(method, params):
    if method == "initialize":
        WORKSPACE[0] = params.get("workspace")
        return {"name": NAME, "version": VERSION,
                "capabilities": params.get("capabilities", []), "tools": [],
                "commands": COMMANDS}
    if method == "commands/run":
        return run_command(params.get("name"), params.get("args", ""))
    if method == "shutdown":
        return None
    raise rpc.RpcError(-32601, "method not found: %s" % method)


if __name__ == "__main__":
    rpc.run(handle)
