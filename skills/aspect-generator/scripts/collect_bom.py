#!/usr/bin/env python3
"""Read a Bazel build_event_json_file and report the dependency nodes an Endor aspect emitted.

This is the Phase-4 completeness/noise check, done via the Build Event Protocol so it sees exactly
what THIS build produced (no stale bazel-bin files from earlier runs polluting a `find`).

Run the aspect with BEP enabled, then point this at the BEP file:

    bazel build <target> \\
      --aspects=//.endorctl/aspects/custom/{ecosystem}/{rule_class}:{rule_class}.bzl%endor_resolve_dependencies \\
      --output_groups=endor_sca_info \\
      --aspects_parameters=external_target_json={} --aspects_parameters=ref=local \\
      --build_event_json_file=/tmp/bep.json --nobuild_event_json_file_path_conversion
    python3 scripts/collect_bom.py /tmp/bep.json

Output: one TAB-separated line per emitted node `internal<TAB>purl<TAB>original_label`, sorted by
label, plus a summary on stderr. Pipe the third column to build the emitted-label set for the
unique-node-inventory diff (compare against scripts/inventory.sh output).

Read the purls for the noise/completeness signals from classification.md:
  - bogus entries (e.g. `pkg:maven/:launcher`) -> kind gate too loose
  - far fewer nodes than the graph should have -> a `_EDGE_ATTRS` entry is missing
  - uniform `@<ref>` versions on third-party deps -> the version source is missing
  - a real package with an `(empty)` purl -> it is wrongly hidden, so widen `_PACKAGE_KINDS`

Exits 1 when nothing was collected, or when one purl is both internal and external.
"""
import json
import sys
from collections import defaultdict


def emitted_files(bep_path):
    files = set()
    with open(bep_path) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            named_set = event.get("namedSetOfFiles")
            if not named_set:
                continue
            for f in named_set.get("files", []):
                uri = f.get("uri", "")
                if uri.startswith("file://") and uri.endswith("_resolved_dependencies.json"):
                    files.add(uri[len("file://"):])
    return files


def split_origin(nodes, key):
    """Return {key: labels of its internal nodes} for keys that have internal and external nodes."""
    labels = defaultdict(lambda: {True: [], False: []})
    for internal, purl, label in nodes:
        if purl != "(empty)":
            labels[key(purl)][internal].append(label)
    return {k: sorted(v[True]) for k, v in sorted(labels.items()) if v[True] and v[False]}


def main(bep_path):
    nodes = set()
    unreadable = 0
    paths = sorted(emitted_files(bep_path))
    for fp in paths:
        try:
            with open(fp) as fh:
                d = json.load(fh)
        except (OSError, json.JSONDecodeError):
            unreadable += 1
            continue
        nodes.add((bool(d.get("internal")), d.get("purl") or "(empty)", d.get("original_label", "")))

    for internal, purl, label in sorted(nodes, key=lambda n: n[2]):
        print(f"{internal}\t{purl}\t{label}")

    empties = [n for n in nodes if n[1] == "(empty)"]
    print(f"\n# {len(nodes)} unique nodes emitted; {len(empties)} with empty purl "
          f"(hidden nodes); {len(paths)} output files seen, {unreadable} unreadable",
          file=sys.stderr)

    # An empty result is a failure, not a pass: it usually means the BEP has bytestream:// URIs
    # (missing --nobuild_event_json_file_path_conversion) or a remote build never materialised the
    # files locally. Exiting 0 here would let the Phase-4 completeness gate pass vacuously.
    if not nodes:
        print("# ERROR: no dependency nodes collected. Check that the build ran with "
              "--output_groups=endor_sca_info and --nobuild_event_json_file_path_conversion, "
              "and that the aspect emitted *_resolved_dependencies.json outputs.", file=sys.stderr)
        return 1
    if unreadable:
        print(f"# WARNING: {unreadable} emitted file(s) could not be read.", file=sys.stderr)

    # A label in the workspace does not prove first-party code: rules_js links npm packages there.
    contradictions = split_origin(nodes, lambda purl: purl)
    for purl, labels in contradictions.items():
        print(f"# ERROR: {purl} is external, but these nodes report it as internal: {', '.join(labels)}. "
              "Add their rule kind to _THIRD_PARTY_KINDS.", file=sys.stderr)
    # The same name in two versions can be a coincidence, so it only needs a look.
    reported = {purl.rsplit("@", 1)[0] for purl in contradictions}
    for name, labels in split_origin(nodes, lambda purl: purl.rsplit("@", 1)[0]).items():
        if name not in reported:
            print(f"# WARNING: {name} is external in one version and internal here: {', '.join(labels)}. "
                  "Check that these are first-party.", file=sys.stderr)
    return 1 if contradictions else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: collect_bom.py <build_event_json_file>")
    sys.exit(main(sys.argv[1]))
