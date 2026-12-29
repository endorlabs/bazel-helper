"""Run: python3 -m unittest discover -s scripts/tests"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import collect_bom  # noqa: E402


class CollectBomTest(unittest.TestCase):
    def run_bom(self, nodes):
        with tempfile.TemporaryDirectory() as root:
            files = []
            for i, (internal, purl, label) in enumerate(nodes):
                path = os.path.join(root, f"{i}_resolved_dependencies.json")
                with open(path, "w") as fh:
                    json.dump({"internal": internal, "purl": purl, "original_label": label}, fh)
                files.append({"uri": "file://" + path})
            bep = os.path.join(root, "bep")
            with open(bep, "w") as fh:
                fh.write(json.dumps({"namedSetOfFiles": {"files": files}}))
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = collect_bom.main(bep)
            return code, out.getvalue(), err.getvalue()

    def test_clean_graph_passes(self):
        code, out, err = self.run_bom([(True, "pkg:npm/app@local", "@@//:app"), (False, "pkg:npm/lodash@4.18.1", "@@npm//:pkg")])
        self.assertEqual(code, 0, err)
        self.assertEqual(len(out.splitlines()), 2)

    def test_same_purl_internal_and_external_fails(self):
        code, _, err = self.run_bom([(True, "pkg:npm/lodash@4.18.1", "@@//:store/lodash"),
                                     (False, "pkg:npm/lodash@4.18.1", "@@npm//:pkg")])
        self.assertEqual(code, 1)
        self.assertIn("@@//:store/lodash", err)

    def test_same_name_other_version_only_warns(self):
        code, _, err = self.run_bom([(True, "pkg:npm/%40js/lib@local", "@@//:lib"), (False, "pkg:npm/%40js/lib@1.0.0", "@@npm//:pkg")])
        self.assertEqual(code, 0)
        self.assertIn("WARNING", err)
        self.assertIn("@@//:lib", err)

    def test_hidden_nodes_are_not_compared(self):
        code, _, err = self.run_bom([(True, "", "@@//:a"), (False, "", "@@npm//:b"), (True, "pkg:npm/app@local", "@@//:app")])
        self.assertEqual(code, 0, err)
        self.assertNotIn("WARNING", err)


if __name__ == "__main__":
    unittest.main()
