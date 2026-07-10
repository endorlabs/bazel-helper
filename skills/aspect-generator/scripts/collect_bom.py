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
"""
import json
import sys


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


def main(bep_path):
    nodes = set()
    for fp in sorted(emitted_files(bep_path)):
        try:
            d = json.load(open(fp))
        except (OSError, json.JSONDecodeError):
            continue
        nodes.add((bool(d.get("internal")), d.get("purl") or "(empty)", d.get("original_label", "")))

    for internal, purl, label in sorted(nodes, key=lambda n: n[2]):
        print(f"{internal}\t{purl}\t{label}")

    empties = [n for n in nodes if n[1] == "(empty)"]
    print(f"\n# {len(nodes)} unique nodes emitted; {len(empties)} with empty purl", file=sys.stderr)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: collect_bom.py <build_event_json_file>")
    main(sys.argv[1])
