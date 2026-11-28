import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plugin  # noqa: E402


def fixture(name):
    with open(os.path.join(HERE, "fixtures", name), encoding="utf-8") as f:
        return f.read()


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def by_name(failures):
    return {f["name"]: f for f in failures}


class ParseLibtest(unittest.TestCase):
    def test_cargo_test_failures_carry_name_file_line_message(self):
        failures, passed, failed = plugin.parse_libtest(fixture("cargo_test.txt"))
        self.assertEqual((passed, failed), (1, 3))
        got = by_name(failures)
        self.assertEqual(sorted(got), ["tests::explicit_panic", "tests::unwrap_none",
                                       "tests::wrong_sum"])
        w = got["tests::wrong_sum"]
        self.assertEqual((w["file"], w["line"]), ("src/lib.rs", 11))
        self.assertIn("sum is off", w["message"])
        self.assertIn("left: 3", w["message"])
        self.assertIn("right: 4", w["message"])
        self.assertEqual(got["tests::explicit_panic"]["message"], "boom: bad state")
        self.assertEqual(got["tests::explicit_panic"]["line"], 14)
        self.assertIn("unwrap()", got["tests::unwrap_none"]["message"])

    def test_nextest_failures_are_listed_once(self):
        failures, passed, failed = plugin.parse_libtest(fixture("nextest.txt"))
        self.assertEqual((passed, failed), (1, 3))
        self.assertEqual(len(failures), 3)  # the summary repeats each FAIL line
        w = by_name(failures)["tests::wrong_sum"]
        self.assertEqual((w["file"], w["line"]), ("src/lib.rs", 11))
        self.assertIn("sum is off", w["message"])

    def test_old_panic_format(self):
        text = ("test a::b ... FAILED\n\nfailures:\n\n---- a::b stdout ----\n"
                "thread 'a::b' panicked at 'index out of bounds', src/x.rs:7:5\n\n"
                "failures:\n    a::b\n\ntest result: FAILED. 0 passed; 1 failed; 0 ignored\n")
        failures, _, _ = plugin.parse_libtest(text)
        self.assertEqual(failures, [{"name": "a::b", "file": "src/x.rs", "line": 7,
                                     "message": "index out of bounds"}])

    def test_doc_test_failure_takes_its_location_from_the_name(self):
        text = ("test src/lib.rs - add (line 3) ... FAILED\n\nfailures:\n\n"
                "---- src/lib.rs - add (line 3) stdout ----\nTest executable failed "
                "(exit status: 101).\n\nfailures:\n    src/lib.rs - add (line 3)\n")
        failures, _, _ = plugin.parse_libtest(text)
        self.assertEqual((failures[0]["file"], failures[0]["line"]), ("src/lib.rs", 3))
        self.assertIn("exit status: 101", failures[0]["message"])

    def test_a_compile_error_is_a_build_failure(self):
        failures, passed, failed = plugin.parse_libtest(fixture("rustc_error.txt"))
        self.assertEqual(failures, [{"name": "(build)", "file": "src/lib.rs", "line": 5,
                                     "message": "mismatched types"}])
        self.assertIsNone(passed)

    def test_green_run_has_no_failures(self):
        failures, passed, failed = plugin.parse_libtest(
            "running 2 tests\ntest a ... ok\ntest b ... ok\n\n"
            "test result: ok. 2 passed; 0 failed; 0 ignored\n")
        self.assertEqual((failures, passed, failed), ([], 2, 0))


class ParseJs(unittest.TestCase):
    def test_node_spec(self):
        failures, passed, failed = plugin.parse_js(fixture("node_spec.txt"))
        self.assertEqual((passed, failed), (1, 2))
        got = by_name(failures)
        w = got["wrong sum"]
        self.assertEqual(w["line"], 4)
        self.assertTrue(w["file"].endswith("a.test.js"))
        self.assertIn("3 !== 4", w["message"])
        self.assertEqual(got["throws"]["message"], "Error: boom")

    def test_tap(self):
        failures, passed, failed = plugin.parse_js(fixture("tap.txt"))
        self.assertEqual((passed, failed), (1, 2))
        got = by_name(failures)
        self.assertEqual((got["wrong sum"]["file"], got["wrong sum"]["line"]),
                         ("/proj/a.test.js", 4))
        self.assertEqual(got["wrong sum"]["message"], "Expected values to be strictly equal: 3 !== 4")
        self.assertEqual(got["throws"]["message"], "boom")

    def test_jest(self):
        failures, passed, failed = plugin.parse_js(fixture("jest.txt"))
        self.assertEqual((passed, failed), (1, 1))
        self.assertEqual(failures, [{
            "name": "sum › adds", "file": "src/sum.test.js", "line": 4,
            "message": "expect(received).toBe(expected) // Object.is equality"}])

    def test_vitest(self):
        failures, passed, failed = plugin.parse_js(fixture("vitest.txt"))
        self.assertEqual((passed, failed), (1, 1))
        self.assertEqual(failures, [{
            "name": "sum > adds", "file": "src/sum.test.js", "line": 4,
            "message": "AssertionError: expected 3 to be 4 // Object.is equality"}])

    def test_unknown_output_parses_to_nothing(self):
        self.assertEqual(plugin.parse_js("something else entirely\n"), ([], None, None))


def fake_bin(tmp, name, script):
    d = os.path.join(tmp, "bin")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\n" + script)
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)
    return d


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.proj = os.path.join(self.tmp, "proj")
        os.makedirs(self.proj)

    def path_with(self, bindir):
        return mock.patch.dict(os.environ, {"PATH": bindir + os.pathsep + os.environ["PATH"]})

    def test_auto_uses_cargo_test_without_nextest_and_returns_structure(self):
        write(os.path.join(self.proj, "Cargo.toml"), "[package]\n")
        bindir = fake_bin(self.tmp, "cargo",
                          'if [ "$1" = nextest ]; then exit 1; fi\n'
                          'echo "$@" > "%s/args"\ncat "%s"\nexit 101\n'
                          % (self.tmp, os.path.join(HERE, "fixtures", "cargo_test.txt")))
        with self.path_with(bindir):
            r = plugin.run_tests({"dir": self.proj, "filter": "tests::", "package": "fx"}, None)
        self.assertTrue(r["is_error"])
        body = json.loads(r["content"])
        self.assertEqual(body["runner"], "cargo")
        self.assertEqual(body["exit_code"], 101)
        self.assertEqual((body["passed"], body["failed"]), (1, 3))
        self.assertEqual(len(body["failures"]), 3)
        self.assertNotIn("output_tail", body)
        with open(os.path.join(self.tmp, "args")) as f:
            self.assertEqual(f.read().strip(), "test --no-fail-fast -p fx tests::")

    def test_auto_prefers_nextest_when_installed(self):
        write(os.path.join(self.proj, "Cargo.toml"), "[package]\n")
        bindir = fake_bin(self.tmp, "cargo",
                          'if [ "$2" = --version ]; then exit 0; fi\n'
                          'cat "%s"\nexit 100\n'
                          % os.path.join(HERE, "fixtures", "nextest.txt"))
        with self.path_with(bindir):
            body = json.loads(plugin.run_tests({"dir": self.proj}, None)["content"])
        self.assertEqual(body["runner"], "nextest")
        self.assertEqual(body["command"], "cargo nextest run --no-fail-fast")
        self.assertEqual(len(body["failures"]), 3)

    def test_green_run_is_not_an_error(self):
        write(os.path.join(self.proj, "package.json"), '{"scripts": {"test": "node --test"}}')
        bindir = fake_bin(self.tmp, "npm", 'echo "ℹ pass 3"\necho "ℹ fail 0"\nexit 0\n')
        with self.path_with(bindir):
            r = plugin.run_tests({"dir": self.proj, "runner": "npm", "filter": "x"}, None)
        self.assertFalse(r["is_error"])
        body = json.loads(r["content"])
        self.assertEqual((body["failed"], body["failures"]), (0, []))

    def test_unparsed_failure_keeps_the_output_tail(self):
        write(os.path.join(self.proj, "package.json"), '{"scripts": {"test": "mocha"}}')
        bindir = fake_bin(self.tmp, "npm", 'echo "1) it breaks"\necho "mocha says no"\nexit 1\n')
        with self.path_with(bindir):
            r = plugin.run_tests({"dir": self.proj}, None)
        self.assertTrue(r["is_error"])
        body = json.loads(r["content"])
        self.assertEqual(body["failures"], [])
        self.assertIn("mocha says no", body["output_tail"])

    def test_build_failure_keeps_the_tail_too(self):
        write(os.path.join(self.proj, "Cargo.toml"), "[package]\n")
        bindir = fake_bin(self.tmp, "cargo", 'if [ "$1" = nextest ]; then exit 1; fi\n'
                                             'cat "%s"\nexit 101\n'
                          % os.path.join(HERE, "fixtures", "rustc_error.txt"))
        with self.path_with(bindir):
            body = json.loads(plugin.run_tests({"dir": self.proj}, None)["content"])
        self.assertEqual(body["failures"][0]["name"], "(build)")
        self.assertIn("could not compile", body["output_tail"])

    def test_a_run_past_the_timeout_is_killed(self):
        write(os.path.join(self.proj, "package.json"), '{"scripts": {"test": "x"}}')
        bindir = fake_bin(self.tmp, "npm", "sleep 30\n")
        started = time.time()
        with self.path_with(bindir):
            r = plugin.run_tests({"dir": self.proj, "timeout_secs": 1}, None)
        self.assertLess(time.time() - started, 15)
        self.assertTrue(r["is_error"])
        self.assertTrue(json.loads(r["content"])["timed_out"])

    def test_workspace_is_the_default_dir(self):
        write(os.path.join(self.proj, "package.json"), '{"scripts": {"test": "x"}}')
        bindir = fake_bin(self.tmp, "npm", 'pwd\nexit 0\n')
        with self.path_with(bindir):
            plugin.run_tests({}, self.proj)  # runs in the workspace
        with self.assertRaises(plugin.ToolError):
            plugin.run_tests({}, None)

    def test_no_project_is_a_tool_error(self):
        r = plugin.call_tool("run_tests", {"dir": self.proj})
        self.assertTrue(r["is_error"])
        self.assertIn("no Cargo.toml or package.json", r["content"])
        r = plugin.call_tool("run_tests", {"dir": self.proj, "runner": "cargo"})
        self.assertIn("no Cargo.toml", r["content"])

    def test_failures_are_capped(self):
        text = "".join("test t%d ... FAILED\n" % i for i in range(80))
        failures, _, _ = plugin.parse_libtest(text)
        self.assertEqual(len(failures), 80)
        write(os.path.join(self.proj, "Cargo.toml"), "[package]\n")
        bindir = fake_bin(self.tmp, "cargo", 'if [ "$1" = nextest ]; then exit 1; fi\n'
                                             'cat <<"EOF"\n%sEOF\nexit 101\n' % text)
        with self.path_with(bindir):
            body = json.loads(plugin.run_tests({"dir": self.proj}, None)["content"])
        self.assertEqual(len(body["failures"]), plugin.MAX_FAILURES)
        self.assertEqual(body["truncated_failures"], 30)


class Protocol(unittest.TestCase):
    def test_initialize_then_call_over_stdio(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        bindir = fake_bin(tmp, "npm", 'echo "ℹ pass 1"\necho "ℹ fail 0"\n')
        write(os.path.join(tmp, "package.json"), '{"scripts": {"test": "x"}}')
        reqs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"capabilities": ["tools"], "workspace": tmp}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "run_tests", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 3, "method": "shutdown"},
        ]
        env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"])
        p = subprocess.run([sys.executable, os.path.join(HERE, "plugin.py")],
                           input="\n".join(json.dumps(r) for r in reqs) + "\n",
                           capture_output=True, text=True, env=env, timeout=60)
        replies = [json.loads(l) for l in p.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3])
        self.assertEqual(replies[0]["result"]["tools"][0]["name"], "run_tests")
        result = replies[1]["result"]
        self.assertFalse(result["is_error"])
        self.assertEqual(json.loads(result["content"])["runner"], "npm")


if __name__ == "__main__":
    unittest.main()
