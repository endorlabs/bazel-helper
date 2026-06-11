"""Probe aspect: dumps each visited target's rule kind and attributes for classification.

Run it with `--aspects=...:discover.bzl%discover --output_groups=endor_discovery` on a single
target. Because `attr_aspects = ["*"]`, it propagates along *every* attribute edge — not just
`deps`/`srcs` — so it surfaces the whole reachable rule-class space, not a curated subset.

Each line is prefixed `ENDOR_DISCOVERY` so it can be grepped out of normal build output. We print
`ctx.rule.attr` and `ctx.attr` whole (not just `dir(...)`) because the struct repr includes the
attribute *values*, which is the only generic signal available — Starlark cannot enumerate a
rule's custom providers, so the attribute values are how we infer the package name/version/edges.
"""

def _discover_impl(target, ctx):
    kind = ctx.rule.kind
    # name + full label: the label is the unique collection key; group/dedup the inventory by it
    # so no legit node is silently gated out (see classification.md "unique node inventory").
    print("ENDOR_DISCOVERY|kind={}|name={}|label={}".format(kind, ctx.label.name, ctx.label))
    print("ENDOR_DISCOVERY_ATTR_NAMES|{}|{}".format(kind, dir(ctx.rule.attr)))
    print("ENDOR_DISCOVERY_RULE_ATTR|{}|{}".format(kind, ctx.rule.attr))
    print("ENDOR_DISCOVERY_CTX_ATTR|{}|{}".format(kind, ctx.attr))

    # Emit a marker file so --output_groups=endor_discovery has something to build, which forces
    # the aspect to run on every node rather than being pruned. declare_file is scoped to the
    # package (not the target), so the filename must include the target name to stay unique when
    # several targets in the same package are visited.
    marker = ctx.actions.declare_file("{}.endor_discovery.marker".format(ctx.label.name))
    ctx.actions.write(output = marker, content = str(ctx.label))
    return [OutputGroupInfo(endor_discovery = depset([marker]))]

discover = aspect(
    implementation = _discover_impl,
    attr_aspects = ["*"],
    # `nonce` exists only to bust Bazel's analysis cache: print()s fire during analysis, and a
    # cached analysis re-emits nothing. Pass a fresh --aspects_parameters=nonce=<value> each run
    # (inventory.sh uses $RANDOM) so the probe re-prints on a target you've already analyzed.
    attrs = {"nonce": attr.string(default = "")},
)
