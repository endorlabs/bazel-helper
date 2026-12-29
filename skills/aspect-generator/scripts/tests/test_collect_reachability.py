"""Run: python3 -m unittest discover -s scripts/tests"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import collect_reachability as cr  # noqa: E402

BIN = ["bazel-out", "cfg", "bin"]


class CheckTest(unittest.TestCase):
    def run_check(self, lang, emitted, shipped, sources=(), extra_groups=None, reviewed=(), all_sources=(),
                  target_sources=()):
        """emitted: list of (prefix, name). Returns (exit code, output)."""
        with tempfile.TemporaryDirectory() as root:
            files = [{"name": n, "pathPrefix": p, "uri": "file://" + os.path.join(root, *p, n)} for p, n in emitted]
            # Nested sets, as Bazel writes them.
            events = [
                {"id": {"namedSet": {"id": "1"}}, "namedSetOfFiles": {"files": files}},
                {"id": {"namedSet": {"id": "0"}}, "namedSetOfFiles": {"fileSets": [{"id": "1"}]}},
                {"id": {"namedSet": {"id": "9"}}, "namedSetOfFiles": {"files": extra_groups or []}},
                {"id": {"targetCompleted": {}}, "completed": {"outputGroup": [
                    {"name": "endor_reachability_info", "fileSets": [{"id": "0"}]},
                    {"name": "endor_sca_info", "fileSets": [{"id": "9"}]},
                ]}},
            ]
            paths = {}
            for name, text in (("bep", "\n".join(map(json.dumps, events))),
                               ("runfiles", "\n".join(shipped)), ("sources", "\n".join(sources)),
                               ("reviewed", "\n".join(reviewed)), ("all", "\n".join(all_sources)),
                               ("target", "\n".join(target_sources))):
                paths[name] = os.path.join(root, name)
                with open(paths[name], "w") as fh:
                    fh.write(text)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = cr.main(["--lang", lang, "--bep", paths["bep"], "--runfiles", paths["runfiles"],
                                "--sources", paths["sources"], "--exec-root", root,
                                "--reviewed", paths["reviewed"], "--all-sources", paths["all"],
                                "--target-sources", paths["target"]])
            return code, out.getvalue()

    def test_js_complete(self):
        code, out = self.run_check("js", [([], "src/a.js")], ["F\tsrc/a.js", "F\tsrc/app.sh"], ["//src:a.js"])
        self.assertEqual(code, 0, out)

    def test_build_tool_source_fails(self):
        code, out = self.run_check("js", [([], "src/a.js"), ([], "tools/gen.js")], ["F\tsrc/a.js"],
                                   all_sources=["//src:a.js (null)", "//tools:gen.js (null)"],
                                   target_sources=["//src:a.js (null)"])
        self.assertEqual(code, 1)
        self.assertIn("build tool file was emitted: tools/gen.js", out)
        self.assertNotIn("emitted: src/a.js", out)

    def test_copied_build_tool_source_fails(self):
        code, out = self.run_check("js", [([], "src/a.js"), (["bazel-out", "darwin-opt-exec-ST-1", "bin"], "tools/gen.js")],
                                   ["F\tsrc/a.js"])
        self.assertEqual(code, 1)
        self.assertIn("tools/gen.js", out)

    def test_shipped_build_tool_is_allowed(self):
        code, out = self.run_check("js", [([], "tools/gen.js")], ["F\ttools/gen.js"], all_sources=["//tools:gen.js"])
        self.assertEqual(code, 0, out)

    def test_reviewed_build_tool_file_passes(self):
        code, out = self.run_check("js", [([], "src/a.js"), ([], "tools/gen.js")], ["F\tsrc/a.js"],
                                   all_sources=["//tools:gen.js"], reviewed=["tools/gen.js\tloaded by a.js"])
        self.assertEqual(code, 0, out)
        self.assertIn("REVIEWED", out)

    def test_many_build_tool_files_are_summarised(self):
        tools = [f"tools/{i:03}.js" for i in range(300)]
        code, out = self.run_check("js", [([], "a.js")] + [([], t) for t in tools], ["F\ta.js"],
                                   all_sources=["//:" + t for t in tools])
        self.assertEqual(code, 1)
        self.assertIn("290 more build tool files", out)
        self.assertLess(len(out.splitlines()), 20)

    def test_empty_group_fails(self):
        code, out = self.run_check("js", [], ["F\tsrc/a.js"])
        self.assertEqual(code, 1)
        self.assertIn("empty", out)

    def test_js_missing_shipped_file_fails(self):
        code, out = self.run_check("js", [([], "src/a.js")], ["F\tsrc/a.js", "F\tsrc/b.js"])
        self.assertEqual(code, 1)
        self.assertIn("src/b.js", out)

    def test_file_of_another_group_does_not_count(self):
        code, _ = self.run_check("js", [([], "src/a.js")], ["F\tsrc/a.js", "F\tsrc/b.js"],
                                 extra_groups=[{"name": "src/b.js"}])
        self.assertEqual(code, 1)

    def test_tree_artifact_is_compared_as_folder(self):
        tree = "bazel-out/cfg/bin/node_modules/lodash"
        code, out = self.run_check("js", [(BIN, "node_modules/lodash/index.js")], ["D\t" + tree])
        self.assertEqual(code, 0, out)
        code, out = self.run_check("js", [([], "a.js")], ["F\ta.js", "D\t" + tree])
        self.assertEqual(code, 1)
        self.assertIn(tree, out)

    def test_js_external_and_symlink_files_warn(self):
        code, out = self.run_check("js", [([], "a.js")], ["F\ta.js", "F\texternal/npm/x.js", "L\tb.js"])
        self.assertEqual(code, 0, out)
        self.assertIn("WARNING", out)
        self.assertIn("npm", out)
        self.assertIn("b.js", out)

    def test_unshipped_source_fails_until_it_has_a_reason(self):
        for reviewed, want in ((), 1), (["src/gone.js"], 1), (["src/gone.js\tbuild script"], 0):
            code, out = self.run_check("js", [([], "a.js")], ["F\ta.js"], ["//src:gone.js", "//src:readme.md"],
                                       reviewed=reviewed)
            self.assertEqual(code, want, out)
            self.assertIn("src/gone.js", out)
            self.assertNotIn("readme", out)

    def test_compiled_typescript_is_covered(self):
        code, out = self.run_check("js", [(BIN, "src/a.js")], ["F\tbazel-out/cfg/bin/src/a.js"], ["//src:a.ts"])
        self.assertEqual(code, 0)
        self.assertNotIn("src/a.ts", out)


if __name__ == "__main__":
    unittest.main()
