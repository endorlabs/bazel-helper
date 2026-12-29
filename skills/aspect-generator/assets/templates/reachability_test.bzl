"""Tests that the {RULE_CLASS} aspect collects call graph inputs along the runtime attributes only.

Emitted only for reachability, and only when the workspace has bazel_skylib. The real aspect has string
parameters, which a test rule cannot attach, so a small aspect calls the same helper with the same
_RUNTIME_ATTRS.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest", "asserts")
load(
    "@//.endorctl/aspects/custom/common:reachability.bzl",
    "get_js_reachability_files",
)
load(":{RULE_CLASS}.bzl", "RUNTIME_ATTRS_FOR_TEST")

_EXT = "js"

def _fake_rule_impl(ctx):
    outs = [ctx.actions.declare_file(name) for name in ctx.attr.outs]
    for out in outs:
        ctx.actions.write(out, "")
    return [DefaultInfo(files = depset(outs), runfiles = ctx.runfiles(files = outs))]

_fake_rule = rule(
    implementation = _fake_rule_impl,
    attrs = dict(
        {name: attr.label_list() for name in RUNTIME_ATTRS_FOR_TEST},
        outs = attr.string_list(),
        build_tool = attr.label_list(),
    ),
)

def _test_aspect_impl(target, ctx):
    files = get_js_reachability_files(target, ctx, RUNTIME_ATTRS_FOR_TEST)
    return [OutputGroupInfo(endor_reachability_info = files)]

_test_aspect = aspect(implementation = _test_aspect_impl, attr_aspects = ["*"])

def _closure_test_impl(ctx):
    env = analysistest.begin(ctx)
    group = analysistest.target_under_test(env)[OutputGroupInfo].endor_reachability_info
    got = sorted([f.basename for f in group.to_list() if f.extension == _EXT])

    # One library for each runtime attribute, behind a wrapper that has no files of its own. The tool
    # must not be there.
    want = ["{}_{}.{}".format(ctx.attr.prefix, name, _EXT) for name in ["app"] + RUNTIME_ATTRS_FOR_TEST]
    asserts.equals(env, sorted(want), got)
    return analysistest.end(env)

_closure_test = analysistest.make(
    _closure_test_impl,
    attrs = {"prefix": attr.string()},
    extra_target_under_test_aspects = [_test_aspect],
)

def {RULE_CLASS}_reachability_test_suite(name):
    deps = {}
    for attr_name in RUNTIME_ATTRS_FOR_TEST:
        lib = "{}_{}".format(name, attr_name)
        _fake_rule(name = lib, outs = [lib + "." + _EXT], tags = ["manual"])
        _fake_rule(name = lib + "_wrapper", tags = ["manual"], **{attr_name: [":" + lib]})
        deps[attr_name] = [":" + lib + "_wrapper"]
    _fake_rule(name = name + "_tool", outs = [name + "_tool." + _EXT], tags = ["manual"])
    _fake_rule(
        name = name + "_app",
        outs = ["{}_app.{}".format(name, _EXT)],
        build_tool = [":" + name + "_tool"],
        tags = ["manual"],
        **deps
    )
    _closure_test(name = name, prefix = name, target_under_test = ":" + name + "_app")
