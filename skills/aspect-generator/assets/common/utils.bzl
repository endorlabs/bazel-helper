"""Self-contained helpers for Endor custom SCA aspects.

No external loads: this file is copied verbatim into a customer workspace at
`.endorctl/aspects/custom/common/utils.bzl` and must work with nothing but Bazel built-ins.
Pure functions are exported with a `_for_test` alias so the generated rule tests can exercise
them without analysing a real target.
"""

def _normalize_label_str(label_str):
    """Normalize a label to the canonical `@@//` form endorctl keys on.

    Bazel renders workspace-internal labels as `//...` or `@//...` depending on context; endorctl
    expects `@@//...`. External labels (`@repo//...`) are left untouched.
    """
    if label_str.startswith("@//"):
        return label_str.replace("@//", "@@//", 1)
    if label_str.startswith("//"):
        return "@@" + label_str
    return label_str

def _is_internal_target(label_str):
    """True if the label refers to the workspace itself rather than an external repository."""
    return (
        label_str.startswith("//") or
        label_str.startswith("@//") or
        label_str.startswith("@@//")
    )

def _purl_encode(s, encode_slash = False):
    s = s.replace("%", "%25").replace("@", "%40").replace("?", "%3F").replace("#", "%23")
    if encode_slash:
        s = s.replace("/", "%2F")
    return s

def _create_purl(ecosystem, package, version):
    """Build a Package URL, or "" if any component is missing (endorctl treats "" as unknown)."""
    if not ecosystem or not package or not version:
        return ""
    return "pkg:{}/{}@{}".format(
        ecosystem,
        _purl_encode(package),
        _purl_encode(version, encode_slash = True),
    )

def _compute_package_version_name(label_str):
    """Derive a filesystem-safe unique name from a label, for the per-target output filename.

    The aspect runs on every node in the graph, so each declared file must have a distinct name;
    the label is unique, so flatten it into one.
    """
    target = label_str
    if target.startswith("@@"):
        target = target[2:]
    if target.startswith("@"):
        target = target[1:]

    parts = target.split("//", 1)
    repo_part = parts[0]
    path_label = parts[1] if len(parts) > 1 else ""
    path_part = path_label.replace("/", "_").replace(":", "_")

    name = repo_part + "_" + path_part
    name = name.strip("_")
    return name if name else "root"

def _to_iterable(obj):
    """Normalize an attribute value to something iterable.

    The container types are an ALLOWLIST, so anything outside the tuple below is wrapped as
    `[obj]`, and that single element then fails the `Target` check in `_collect_dependency_files`
    and is dropped silently. Adding a new container shape means adding it here as well.
    `attr.label_keyed_string_dict` (e.g. the link attrs of `npm_package_store`) is the case that
    matters, because iterating the dict yields its Target keys. Mirrors `shared/utils.bzl` in the
    Endor monorepo.
    """
    if not obj:
        return []
    if type(obj) not in ("list", "tuple", "dict", "set", "depset"):
        return [obj]
    return obj

def _get_dependency_list(deps):
    """Map a list of dependency Targets to their normalized label strings (the graph edges).

    Targets that the aspect did not visit are left out. Those are source files, for example in `srcs`:
    they have no node, so an edge to them would point at nothing.
    """
    labels = []
    for dep in _to_iterable(deps):
        if type(dep) == "Target" and OutputGroupInfo in dep and hasattr(dep[OutputGroupInfo], "endor_sca_info"):
            labels.append(_normalize_label_str(str(dep.label)))
    return labels

def _collect_dependency_files(nodes):
    """Gather child `endor_sca_info` files so the whole subtree is collectible from the root.

    Guarded with a `Target` type check because callers may pass arbitrary attribute values when
    collecting across all edges, not just label lists.
    """
    files = []
    for node in _to_iterable(nodes):
        if type(node) != "Target":
            continue
        if OutputGroupInfo in node and hasattr(node[OutputGroupInfo], "endor_sca_info"):
            files += node[OutputGroupInfo].endor_sca_info.to_list()
    return files

def _collect_files_from_all_attrs(rule_attr):
    """Collect transitive `endor_sca_info` files across *every* attribute edge.

    Because the aspect propagates with `attr_aspects = ["*"]`, dependency files can be reached
    through attributes other than the ones we treat as graph edges. Sweeping all attributes here
    keeps the collected subtree complete regardless of which attribute a child hangs off of.

    Prefer `collect_depsets_from_all_attrs` in aspect implementations: this variant flattens with
    `.to_list()` at every node, which is quadratic over the graph.
    """
    files = []
    for attr_name in dir(rule_attr):
        files += _collect_dependency_files(getattr(rule_attr, attr_name))
    return files

def _collect_dependency_depsets(nodes):
    """Gather children's `endor_sca_info` depsets WITHOUT flattening them.

    Returned depsets are meant for the `transitive` argument of a new `depset`, so each node adds
    only its own file and lets Bazel share the children's already-built depsets.
    """
    depsets = []
    for node in _to_iterable(nodes):
        if type(node) != "Target":
            continue
        if OutputGroupInfo in node and hasattr(node[OutputGroupInfo], "endor_sca_info"):
            depsets.append(node[OutputGroupInfo].endor_sca_info)
    return depsets

def _collect_depsets_from_all_attrs(rule_attr):
    """`_collect_files_from_all_attrs`, but returning unflattened depsets.

    Each node's own output group is then `depset([output_file], transitive = <these>)`, which keeps
    collection linear in the graph instead of re-flattening every subtree at every node. This is
    what the shipped Endor aspects do (`get_dependency_file_depsets` in the monorepo's
    `shared/utils.bzl`), and it matters here because `attr_aspects = ["*"]` visits every node.
    """
    depsets = []
    for attr_name in dir(rule_attr):
        depsets += _collect_dependency_depsets(getattr(rule_attr, attr_name))
    return depsets

# Public API.
normalize_label_str = _normalize_label_str
is_internal_target = _is_internal_target
create_purl = _create_purl
compute_package_version_name = _compute_package_version_name
get_dependency_list = _get_dependency_list
collect_dependency_files = _collect_dependency_files
collect_files_from_all_attrs = _collect_files_from_all_attrs
collect_dependency_depsets = _collect_dependency_depsets
collect_depsets_from_all_attrs = _collect_depsets_from_all_attrs

# Test-only exports (pure functions; do not consume outside tests).
normalize_label_str_for_test = _normalize_label_str
is_internal_target_for_test = _is_internal_target
create_purl_for_test = _create_purl
compute_package_version_name_for_test = _compute_package_version_name
to_iterable_for_test = _to_iterable
