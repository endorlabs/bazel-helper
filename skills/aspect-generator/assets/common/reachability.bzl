"""Call graph inputs for Endor custom aspects (JavaScript only).

Collects the files that endorctl reads from the `endor_reachability_info` output group. Copied into
the workspace as `.endorctl/aspects/custom/common/reachability.bzl`, and only loaded by aspects that
need it. See references/reachability.md for the contract.

Ported from the Endor monorepo. When that file changes, compare it with this one:
  src/bazel/aspects/javascript/common/utils.bzl  (_get_reachability_files)
"""

REACHABILITY_GROUP = "endor_reachability_info"

def _targets(value):
    """Return the Targets in an attribute value of any shape."""
    if type(value) == "Target":
        return [value]
    if type(value) == "dict":
        # A dict attribute can hold the labels in its keys or in its values.
        value = value.keys() + value.values()
    if type(value) not in ("list", "tuple"):
        return []
    return [v for v in value if type(v) == "Target"]

def _child_depsets(rule_attr, runtime_attrs):
    depsets = []
    for attr_name in runtime_attrs:
        for node in _targets(getattr(rule_attr, attr_name, None)):
            if OutputGroupInfo in node and hasattr(node[OutputGroupInfo], REACHABILITY_GROUP):
                depsets.append(getattr(node[OutputGroupInfo], REACHABILITY_GROUP))
    return depsets

def get_js_reachability_files(target, ctx, runtime_attrs):
    """Collect the files that a JavaScript target ships, and those of its runtime dependencies.

    The dependencies are collected as well as the runfiles, because some rules (js_library in
    rules_js 3.x) leave the sources of their dependencies out of their own runfiles.

    Args:
      target: The target being analyzed.
      ctx: The aspect context.
      runtime_attrs: Names of the attributes that lead to runtime code.

    Returns:
      A depset for the endor_reachability_info output group.
    """
    info = target[DefaultInfo]
    transitive = [info.files]
    if info.default_runfiles:
        transitive.append(info.default_runfiles.files)
    return depset(transitive = transitive + _child_depsets(ctx.rule.attr, runtime_attrs))
