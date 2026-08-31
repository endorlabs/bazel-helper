"""Unit tests for the {RULE_CLASS} aspect's pure extraction functions.

These assert that name/version/label parsing behaves as classified in Phase 2, using
representative attribute values observed in the Phase-1 discovery dump. Pure-function tests are
fast and need no real target. Requires bazel_skylib; this file is only emitted when skylib is
present in the workspace.
"""

load("@bazel_skylib//lib:unittest.bzl", "asserts", "unittest")
load(
    ":{RULE_CLASS}.bzl",
    "extract_name_for_test",
    "extract_version_for_test",
    "has_real_coordinate_for_test",
    "name_from_label_for_test",
)

def _name_test(ctx):
    env = unittest.begin(ctx)

    # >>> FILL: use real attribute values from the Phase-1 dump for this rule class.
    asserts.equals(
        env,
        "github.com/example/pkg",
        extract_name_for_test(struct(importpath = "github.com/example/pkg"), "@@//x:y"),
    )

    # First-party target with no explicit name attr falls back to the label's last segment.
    asserts.equals(
        env,
        "server",
        extract_name_for_test(struct(), "@@//services/api:server"),
    )

    return unittest.end(env)

def _version_test(ctx):
    env = unittest.begin(ctx)

    # >>> FILL: real version attribute value.
    #
    # >>> FILL (golang ecosystem ONLY): rule.bzl's golang FILL gives `_extract_version` a third
    #     parameter, `json_go_mod`. Both calls below must gain it or the generated test fails to
    #     analyse. Use a real module map, for example:
    #       extract_version_for_test(
    #           struct(importpath = "github.com/example/pkg"),
    #           "local",
    #           '{"github.com/example/pkg": "v1.2.3"}',
    #       )  # -> "v1.2.3", resolved by walking the import path up to a module key
    #     and pass "{}" for the case that must fall back to the injected ref.
    asserts.equals(
        env,
        "1.2.3",
        extract_version_for_test(struct(version = "1.2.3"), "local"),
    )

    # First-party target with no version uses the injected ref.
    asserts.equals(
        env,
        "deadbeef",
        extract_version_for_test(struct(), "deadbeef"),
    )

    return unittest.end(env)

def _coordinate_test(ctx):
    env = unittest.begin(ctx)

    # >>> FILL: use a real tooling node and a real package node from the Phase-1 dump. This gate is
    # what keeps build tooling out of the SBOM, and getting it wrong is silent — too strict hides
    # real packages, too loose emits `pkg:.../:launcher`-style noise.
    asserts.false(
        env,
        has_real_coordinate_for_test(struct(), "zip", "@@maven//:zip"),
        "an external node whose name came only from the label fallback is tooling, not a package",
    )
    asserts.true(
        env,
        has_real_coordinate_for_test(
            struct(importpath = "github.com/example/pkg"),
            "github.com/example/pkg",
            "@@repo//x:y",
        ),
        "a node carrying an attribute-sourced coordinate is a real package",
    )

    return unittest.end(env)

def _label_test(ctx):
    env = unittest.begin(ctx)
    asserts.equals(env, "server", name_from_label_for_test("@@//services/api:server"))
    asserts.equals(env, "pkg/lib", name_from_label_for_test("@@//pkg/lib"))
    return unittest.end(env)

name_test = unittest.make(_name_test)
version_test = unittest.make(_version_test)
coordinate_test = unittest.make(_coordinate_test)
label_test = unittest.make(_label_test)

def {RULE_CLASS}_test_suite(name):
    unittest.suite(
        name,
        name_test,
        version_test,
        coordinate_test,
        label_test,
    )
