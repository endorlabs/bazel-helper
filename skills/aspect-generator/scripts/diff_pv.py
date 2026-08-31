#!/usr/bin/env python3
"""Diff two endorctl PackageVersion JSON objects — e.g. a custom-aspect scan vs an OSS-aspect scan.

This is the rigorous "does the custom aspect reproduce a normal scan" check. Fetch each
PackageVersion (`endorctl api get -r PackageVersion --uuid <id> -n <ns> -a <api> -o json > a.json`)
for both runs, then:

    python3 scripts/diff_pv.py custom.json oss.json

Compares the fields that define the SBOM — `spec.resolved_dependencies`,
`spec.unresolved_dependencies` (by dependency name/purl), and the `dependency_graph` node count —
and prints counts, set differences, and whether each field is identical.

Interpreting the diff (see references/classification.md):
  - same packages, different versions (one side `@<ref>`)  -> missing version source
  - extra nodes only in custom (toolchains, `:launcher`)   -> kind gate / coordinate check too loose
  - far fewer nodes in custom                              -> a `_EDGE_ATTRS` edge is missing
"""
import json
import sys


# PackageVersion.spec.unresolved_dependencies is a REPEATED PackageVersionDependency (a JSON list),
# while spec.resolved_dependencies is a Bom message whose deps hang off a "dependencies" key.
# Treating both as the latter made the unresolved comparison always report 0 == 0, i.e. "identical"
# for any two scans. Handle both shapes.
def _dep_list(pv, field):
    raw = pv.get("spec", {}).get(field)
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        deps = raw.get("dependencies", [])
        if isinstance(deps, dict):  # map<name, dep> form
            return list(deps.values())
        return deps
    return []


# A PackageVersionDependency wraps its coordinates in a per-ecosystem block
# (e.g. {"maven": {"group_id": ..., "artifact_id": ...}}), so there is no top-level "name".
# These are the oneof field names of PackageVersionDependency.native_dependency.
_ECOSYSTEM_KEYS = (
    "maven", "go", "cargo", "pypi", "npm", "gem", "nuget", "packagist",
    "githubaction", "cocoapod", "hugging_face", "c", "swift", "conan",
)

_NAME_FIELDS = ("group_id", "artifact_id", "package", "name", "crate", "module")

# The key MUST carry the version. Each spec names it differently, and several carry a constraint
# rather than a resolved version. Keying on the coordinate alone makes a dep pinned to the injected
# `ref` and the same dep at its real version collapse into one entry, so the "missing version
# source" failure mode this script exists to surface would report identical.
_VERSION_FIELDS = ("version", "version_constraints", "version_constraint", "revision")


def _first(d, fields):
    for f in fields:
        if d.get(f):
            return str(d[f])
    return ""


def _dep_key(d):
    if not isinstance(d, dict):
        return str(d)
    if d.get("purl"):
        return str(d["purl"])  # a purl already encodes the version
    for eco in _ECOSYSTEM_KEYS:
        block = d.get(eco)
        if isinstance(block, dict):
            coord = ":".join(str(block[f]) for f in _NAME_FIELDS if block.get(f))
            if coord:
                version = _first(block, _VERSION_FIELDS)
                return "{}:{}@{}".format(eco, coord, version) if version else "{}:{}".format(eco, coord)
    name = _first(d, ("name", "package"))
    if name:
        version = _first(d, _VERSION_FIELDS)
        return "{}@{}".format(name, version) if version else name
    return json.dumps(d, sort_keys=True)


def dep_names(pv, field):
    return {_dep_key(d) for d in _dep_list(pv, field)}


def graph(pv):
    g = pv.get("spec", {}).get("resolved_dependencies", {}).get("dependency_graph", {})
    return g if isinstance(g, dict) else {}


def _print_diff(label, a_set, b_set, limit=10):
    print(f"== {label}: A={len(a_set)} B={len(b_set)} identical={a_set == b_set}")
    only_a = sorted(a_set - b_set)
    only_b = sorted(b_set - a_set)
    for x in only_a[:limit]:
        print(f"   A-only: {x}")
    if len(only_a) > limit:
        print(f"   ... +{len(only_a) - limit} more A-only")
    for x in only_b[:limit]:
        print(f"   B-only: {x}")
    if len(only_b) > limit:
        print(f"   ... +{len(only_b) - limit} more B-only")


def _load(path):
    """Parse a PackageVersion JSON, tolerating endorctl's upgrade banner on stdout."""
    with open(path) as fh:
        text = fh.read()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        if start == -1:
            sys.exit(f"{path}: no JSON object found")
        try:
            return json.loads(text[start:])
        except json.JSONDecodeError as exc:
            sys.exit(f"{path}: not valid JSON ({exc}); strip any endorctl banner lines")


def main(a_path, b_path):
    a = _load(a_path)
    b = _load(b_path)
    print(f"A: {a.get('meta', {}).get('name', '?')}")
    print(f"B: {b.get('meta', {}).get('name', '?')}\n")
    differed = False
    for field in ("resolved_dependencies", "unresolved_dependencies"):
        a_set, b_set = dep_names(a, field), dep_names(b, field)
        _print_diff(field, a_set, b_set)
        if a_set != b_set:
            differed = True
        if not a_set and not b_set:
            print(f"   (both sides empty for {field} — check the capture actually contains it)")
    print(f"\n== dependency_graph nodes: A={len(graph(a))} B={len(graph(b))}")
    if len(graph(a)) != len(graph(b)):
        differed = True
    return 1 if differed else 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: diff_pv.py <packageversion_a.json> <packageversion_b.json>")
    sys.exit(main(sys.argv[1], sys.argv[2]))
