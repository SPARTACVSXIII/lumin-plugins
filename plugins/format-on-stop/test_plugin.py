import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plugin  # noqa: E402

# A formatter that upper-cases its input; one that always fails.
UPPER = [sys.executable, "-c", "import sys; sys.stdout.write(sys.stdin.read().upper())"]
BROKEN = [sys.executable, "-c", "import sys; sys.stderr.write('syntax error line 3'); sys.exit(2)"]


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Project(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        plugin.STATE.update(workspace=None, pending={})
        patch = mock.patch.object(plugin.rpc, "log")
        self.log = patch.start()
        self.addCleanup(patch.stop)

    def config(self, formatters):
        os.makedirs(os.path.join(self.root, ".lumin"), exist_ok=True)
        write(os.path.join(self.root, plugin.CONFIG), json.dumps({"formatters": formatters}))

    def edit(self, rel, session="s1", tool="edit", key="path"):
        plugin.hook_event({"event": "post_tool_use", "payload": {
            "session_id": session, "cwd": self.root, "tool": tool, "input": {key: rel}}})

    def stop(self, session="s1", active=False):
        return plugin.hook_event({"event": "stop", "payload": {
            "session_id": session, "cwd": self.root, "stop_hook_active": active}})


class Formatting(Project):
    def test_a_stop_formats_the_files_the_turn_edited(self):
        self.config({".txt": UPPER})
        write(os.path.join(self.root, "a.txt"), "hello\n")
        write(os.path.join(self.root, "untouched.txt"), "hello\n")
        self.edit("a.txt")
        self.assertEqual(self.stop(), {"action": "continue"})
        self.assertEqual(read(os.path.join(self.root, "a.txt")), "HELLO\n")
        self.assertEqual(read(os.path.join(self.root, "untouched.txt")), "hello\n")
        self.log.assert_called_once_with("format-on-stop: formatted a.txt")

    def test_write_tool_and_absolute_paths_count(self):
        self.config({".txt": UPPER})
        write(os.path.join(self.root, "w.txt"), "x\n")
        self.edit(os.path.join(self.root, "w.txt"), tool="write")
        self.stop()
        self.assertEqual(read(os.path.join(self.root, "w.txt")), "X\n")

    def test_other_tools_and_a_second_stop_do_nothing(self):
        self.config({".txt": UPPER})
        write(os.path.join(self.root, "a.txt"), "x\n")
        self.edit("a.txt", tool="bash")
        self.stop()
        self.assertEqual(read(os.path.join(self.root, "a.txt")), "x\n")
        self.edit("a.txt")
        self.stop()
        write(os.path.join(self.root, "a.txt"), "y\n")  # edited outside the turn
        self.stop()
        self.assertEqual(read(os.path.join(self.root, "a.txt")), "y\n")

    def test_files_outside_the_workspace_are_never_touched(self):
        self.config({".txt": UPPER})
        outside = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(outside, ignore_errors=True))
        write(os.path.join(outside, "o.txt"), "x\n")
        os.symlink(os.path.join(outside, "o.txt"), os.path.join(self.root, "link.txt"))
        self.edit(os.path.join(outside, "o.txt"))
        self.edit("link.txt")
        self.edit("../escape.txt")
        self.stop()
        self.assertEqual(read(os.path.join(outside, "o.txt")), "x\n")

    def test_sessions_do_not_share_their_files(self):
        self.config({".txt": UPPER})
        write(os.path.join(self.root, "a.txt"), "x\n")
        self.edit("a.txt", session="one")
        self.stop(session="two")
        self.assertEqual(read(os.path.join(self.root, "a.txt")), "x\n")
        self.stop(session="one")
        self.assertEqual(read(os.path.join(self.root, "a.txt")), "X\n")

    def test_a_file_the_formatter_refuses_is_left_alone_and_reported(self):
        self.config({".txt": BROKEN})
        write(os.path.join(self.root, "a.txt"), "x\n")
        self.edit("a.txt")
        r = self.stop()
        self.assertEqual(r["action"], "block")
        self.assertIn("a.txt", r["message"])
        self.assertIn("syntax error line 3", r["message"])
        self.assertEqual(read(os.path.join(self.root, "a.txt")), "x\n")

    def test_a_refusal_does_not_block_twice(self):
        self.config({".txt": BROKEN})
        write(os.path.join(self.root, "a.txt"), "x\n")
        self.edit("a.txt")
        self.assertEqual(self.stop(active=True), {"action": "continue"})

    def test_config_null_turns_a_default_off(self):
        self.config({".rs": None, ".txt": UPPER})
        write(os.path.join(self.root, "a.rs"), "fn  main( ){}\n")
        self.edit("a.rs")
        self.assertEqual(self.stop(), {"action": "continue"})
        self.assertEqual(read(os.path.join(self.root, "a.rs")), "fn  main( ){}\n")

    def test_a_broken_config_is_reported_not_fatal(self):
        os.makedirs(os.path.join(self.root, ".lumin"))
        write(os.path.join(self.root, plugin.CONFIG), "{nope")
        write(os.path.join(self.root, "a.txt"), "x\n")
        self.edit("a.txt")
        r = self.stop()
        self.assertEqual(r["action"], "block")
        self.assertIn("format-on-stop.json", r["message"])

    def test_file_mode_survives_a_rewrite(self):
        self.config({".txt": UPPER})
        p = os.path.join(self.root, "run.txt")
        write(p, "x\n")
        os.chmod(p, 0o755)
        self.edit("run.txt")
        self.stop()
        self.assertEqual(read(p), "X\n")
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o755)

    def test_git_is_never_run(self):
        self.config({".txt": UPPER})
        subprocess.run(["git", "init", "-q", self.root], check=True)
        bindir = os.path.join(self.root, "fakebin")
        os.makedirs(bindir)
        marker = os.path.join(self.root, "git-was-run")
        write(os.path.join(bindir, "git"), '#!/bin/sh\ntouch "%s"\n' % marker)
        os.chmod(os.path.join(bindir, "git"), 0o755)
        write(os.path.join(self.root, "a.txt"), "x\n")
        self.edit("a.txt")
        with mock.patch.dict(os.environ, {"PATH": bindir + os.pathsep + os.environ["PATH"]}):
            self.stop()
        self.assertEqual(read(os.path.join(self.root, "a.txt")), "X\n")
        self.assertFalse(os.path.exists(marker))
        log = subprocess.run(["git", "-C", self.root, "log"], capture_output=True, text=True)
        self.assertNotEqual(log.returncode, 0)  # still no commit


class Defaults(Project):
    def test_rust_edition_comes_from_the_nearest_cargo_toml(self):
        os.makedirs(os.path.join(self.root, "crate", "src"))
        write(os.path.join(self.root, "crate", "Cargo.toml"), '[package]\nedition = "2018"\n')
        f = os.path.join(self.root, "crate", "src", "lib.rs")
        self.assertEqual(plugin.rust_edition(f, self.root), "2018")
        write(os.path.join(self.root, "crate", "Cargo.toml"), "[package]\nedition.workspace = true\n")
        write(os.path.join(self.root, "Cargo.toml"), '[workspace.package]\nedition = "2024"\n')
        self.assertEqual(plugin.rust_edition(f, self.root), "2024")

    def test_default_formatter_per_extension(self):
        def which(name):
            return "/bin/" + name if name in ("rustfmt", "gofmt", "black") else None
        with mock.patch.object(plugin.shutil, "which", which):
            f = lambda n: plugin.formatter_for(os.path.join(self.root, n), self.root, {})  # noqa: E731
            self.assertEqual(f("a.rs")[:2], ["rustfmt", "--edition"])
            self.assertEqual(f("a.go"), ["gofmt"])
            self.assertEqual(f("a.py")[0], "black")  # no ruff on this PATH
            self.assertIsNone(f("a.md"))
            self.assertIsNone(f("a.ts"))  # prettier: not installed here
            os.makedirs(os.path.join(self.root, "node_modules", ".bin"))
            p = os.path.join(self.root, "node_modules", ".bin", "prettier")
            write(p, "#!/bin/sh\n")
            os.chmod(p, 0o755)
            self.assertEqual(f("a.ts"), [p, "--stdin-filepath", "{file}"])

    @unittest.skipUnless(shutil.which("rustfmt"), "rustfmt not installed")
    def test_rustfmt_formats_a_rust_file(self):
        write(os.path.join(self.root, "Cargo.toml"), '[package]\nedition = "2021"\n')
        p = os.path.join(self.root, "a.rs")
        write(p, "fn  main( ){let x=1;}\n")
        self.edit("a.rs")
        self.assertEqual(self.stop(), {"action": "continue"})
        self.assertEqual(read(p), "fn main() {\n    let x = 1;\n}\n")

    @unittest.skipUnless(shutil.which("rustfmt"), "rustfmt not installed")
    def test_rustfmt_leaves_a_file_it_cannot_parse(self):
        p = os.path.join(self.root, "a.rs")
        write(p, "fn main( {\n")
        self.edit("a.rs")
        r = self.stop()
        self.assertEqual(r["action"], "block")
        self.assertIn("unclosed delimiter", r["message"])
        self.assertEqual(read(p), "fn main( {\n")


class Protocol(unittest.TestCase):
    def test_hook_events_over_stdio(self):
        root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        os.makedirs(os.path.join(root, ".lumin"))
        write(os.path.join(root, plugin.CONFIG), json.dumps({".txt": UPPER}))
        write(os.path.join(root, "a.txt"), "hi\n")
        base = {"session_id": "s", "cwd": root}
        reqs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"capabilities": ["hooks"]}},
            {"jsonrpc": "2.0", "id": 2, "method": "hooks/event", "params": {
                "event": "post_tool_use",
                "payload": dict(base, tool="edit", input={"path": "a.txt"}, output="ok")}},
            {"jsonrpc": "2.0", "id": 3, "method": "hooks/event", "params": {
                "event": "stop", "payload": dict(base, stop_hook_active=False)}},
            {"jsonrpc": "2.0", "id": 4, "method": "shutdown"},
        ]
        p = subprocess.run([sys.executable, os.path.join(HERE, "plugin.py")],
                           input="\n".join(json.dumps(r) for r in reqs) + "\n",
                           capture_output=True, text=True, timeout=60)
        lines = [json.loads(l) for l in p.stdout.splitlines()]
        replies = {m["id"]: m["result"] for m in lines if "id" in m}
        self.assertEqual(replies[2], {"action": "continue"})
        self.assertEqual(replies[3], {"action": "continue"})
        self.assertEqual(replies[1]["capabilities"], ["hooks"])
        self.assertEqual(read(os.path.join(root, "a.txt")), "HI\n")
        logs = [m for m in lines if m.get("method") == "log"]
        self.assertIn("formatted a.txt", logs[0]["params"]["message"])


if __name__ == "__main__":
    unittest.main()
