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


def dep_names(pv, field):
    spec = pv.get("spec", {}).get(field, {})
    deps = spec.get("dependencies", []) if isinstance(spec, dict) else []
    out = set()
    for d in deps:
        out.add(d.get("name") or d.get("package") or json.dumps(d, sort_keys=True))
    return out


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


def main(a_path, b_path):
    a = json.load(open(a_path))
    b = json.load(open(b_path))
    print(f"A: {a.get('meta', {}).get('name', '?')}")
    print(f"B: {b.get('meta', {}).get('name', '?')}\n")
    for field in ("resolved_dependencies", "unresolved_dependencies"):
        _print_diff(field, dep_names(a, field), dep_names(b, field))
    print(f"\n== dependency_graph nodes: A={len(graph(a))} B={len(graph(b))}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: diff_pv.py <packageversion_a.json> <packageversion_b.json>")
    main(sys.argv[1], sys.argv[2])
