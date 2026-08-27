"""Provider carrying per-target dependency metadata collected by Endor custom SCA aspects.

Kept identical in shape to the metadata endorctl expects so the JSON serialization
(`json.encode`) produces the fields the Build Event Protocol reader looks for.

The field set is CLOSED. endorctl parses each emitted file with `protojson.Unmarshal` into
`aspects.v1.DependencyNode` without `DiscardUnknown`, so adding a field here makes the parse fail
and aborts the whole scan ("unable to parse dependency file"). Only these six fields exist.
"""

EndorDependencyInfo = provider(
    doc = "Dependency metadata for a single Bazel target, emitted as JSON for endorctl.",
    fields = {
        "original_label": "Canonical target label (normalized to the @@// form).",
        "purl": "Package URL identifying this node's package@version.",
        "dependencies": "List of direct dependency labels (graph edges).",
        "internal": "True for first-party/workspace targets, False for third-party.",
        "vendored": "True if this is a vendored dependency.",
        "hide": "True for a node that is not a package but sits on real edges. endorctl drops " +
                "the node and rewires its importers to its dependencies (it does NOT truncate " +
                "the subtree), so use this instead of emitting no node at all.",
    },
)
