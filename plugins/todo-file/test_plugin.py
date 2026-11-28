import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plugin  # noqa: E402


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class TodoFile(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        plugin.WORKSPACE[0] = self.root
        self.todo = os.path.join(self.root, "TODO.md")

    def run_cmd(self, args):
        return plugin.run_command("todo-file", args)["output"]

    def test_add_creates_the_file_with_a_header(self):
        self.assertEqual(self.run_cmd("fix the flaky login test"),
                         "added to TODO.md: fix the flaky login test")
        self.assertEqual(read(self.todo), "# TODO\n\n- [ ] fix the flaky login test\n")

    def test_add_appends_to_an_existing_file_and_keeps_it(self):
        write(self.todo, "# Plans\n\nSome prose.\n- [x] old\n")
        self.run_cmd("add second thing")
        self.assertEqual(read(self.todo),
                         "# Plans\n\nSome prose.\n- [x] old\n- [ ] second thing\n")

    def test_add_adds_the_missing_final_newline(self):
        write(self.todo, "- [ ] one")
        self.run_cmd("two")
        self.assertEqual(read(self.todo), "- [ ] one\n- [ ] two\n")

    def test_the_same_open_item_is_not_added_twice(self):
        self.run_cmd("once")
        self.assertIn("already in TODO.md", self.run_cmd("once"))
        self.assertEqual(read(self.todo).count("once"), 1)

    def test_text_is_one_line(self):
        self.run_cmd("a\nb   c")
        self.assertEqual(read(self.todo).splitlines()[-1], "- [ ] a b c")

    def test_list_numbers_open_items_only(self):
        write(self.todo, "# T\n- [ ] a\n- [x] b\n* [ ] c\n")
        self.assertEqual(self.run_cmd("list"), "1. a\n2. c")
        write(self.todo, "- [x] b\n")
        self.assertEqual(self.run_cmd("list"), "nothing open in TODO.md")

    def test_done_ticks_the_nth_open_item(self):
        write(self.todo, "# T\n- [ ] a\n- [x] b\n- [ ] c\n")
        self.assertEqual(self.run_cmd("done 2"), "done: c")
        self.assertEqual(read(self.todo), "# T\n- [ ] a\n- [x] b\n- [x] c\n")
        self.assertIn("no open item 5", self.run_cmd("done 5"))
        self.assertIn("usage", self.run_cmd("done soon"))

    def test_list_is_a_word_only_alone(self):
        self.run_cmd("list the failing tests")
        self.assertIn("- [ ] list the failing tests", read(self.todo))

    def test_empty_and_long_text(self):
        self.assertIn("usage", self.run_cmd(""))
        self.assertIn("usage", self.run_cmd("add   "))
        self.assertIn("keep an item under", self.run_cmd("x" * 600))
        self.assertFalse(os.path.exists(self.todo))

    def test_a_symlink_out_of_the_workspace_is_refused(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(outside, ignore_errors=True))
        target = os.path.join(outside, "secret.md")
        write(target, "keep\n")
        os.symlink(target, self.todo)
        self.assertIn("symlink out of the workspace", self.run_cmd("x"))
        self.assertIn("symlink out of the workspace", self.run_cmd("list"))
        self.assertEqual(read(target), "keep\n")

    def test_a_symlink_inside_the_workspace_is_followed(self):
        real = os.path.join(self.root, "docs-todo.md")
        write(real, "- [ ] a\n")
        os.symlink(real, self.todo)
        self.run_cmd("b")
        self.assertEqual(read(real), "- [ ] a\n- [ ] b\n")
        self.assertTrue(os.path.islink(self.todo))

    def test_no_workspace_says_so(self):
        plugin.WORKSPACE[0] = None
        self.assertIn("no workspace", self.run_cmd("x"))

    def test_other_files_are_never_touched(self):
        write(os.path.join(self.root, "notes.md"), "n\n")
        self.run_cmd("x")
        self.assertEqual(sorted(os.listdir(self.root)), ["TODO.md", "notes.md"])


class Protocol(unittest.TestCase):
    def test_initialize_lists_the_command_and_run_writes(self):
        root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        reqs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"capabilities": ["commands"], "workspace": root}},
            {"jsonrpc": "2.0", "id": 2, "method": "commands/run",
             "params": {"name": "todo-file", "args": "ship it"}},
            {"jsonrpc": "2.0", "id": 3, "method": "shutdown"},
        ]
        p = subprocess.run([sys.executable, os.path.join(HERE, "plugin.py")],
                           input="\n".join(json.dumps(r) for r in reqs) + "\n",
                           capture_output=True, text=True, timeout=60)
        replies = {m["id"]: m["result"] for m in map(json.loads, p.stdout.splitlines())}
        self.assertEqual(replies[1]["commands"][0]["name"], "todo-file")
        self.assertEqual(replies[2], {"output": "added to TODO.md: ship it"})
        self.assertEqual(read(os.path.join(root, "TODO.md")), "# TODO\n\n- [ ] ship it\n")


if __name__ == "__main__":
    unittest.main()
