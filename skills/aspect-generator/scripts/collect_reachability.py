#!/usr/bin/env python3
"""Check that an aspect emitted every file that endorctl needs for a call graph.

Normally run by scripts/reachability_dry_run.sh, which prepares the inputs. It compares:

  emitted   the endor_reachability_info output group in the build event file
  shipped   the runfiles of the target, from assets/discovery/runfiles.bzl
  sources   the first-party source files below the target, from bazel cquery
  tools     first-party source files that only a build tool (an exec dependency) leads to, from bazel cquery

Exits 1 when the call graph would be wrong or absent. A source file that was neither shipped nor emitted
fails too, until --reviewed names a file with a line `path<TAB>reason` for it. The runfiles of the target
can hide a missing runtime attribute, and those sources are then the only sign of it.

A build tool file that was emitted and not shipped fails as well: functions of the tool would enter the
call graph of the target. A tool attribute with cfg = "target" cannot be told apart from runtime code.
"""
import argparse
import json
import os
import re
import sys
from urllib.parse import unquote, urlparse

GROUP = "endor_reachability_info"
EXTENSIONS = {
    "js": (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx"),
}
OUTPUT_PREFIX = re.compile(r"^bazel-out/[^/]+/bin/")
# Bazel builds tools in an exec configuration, which has its own output folder.
EXEC_OUTPUT = re.compile(r"^bazel-out/[^/]*-exec(-[^/]*)?/bin/")
MAX_TOOL_ERRORS = 10

def read_lines(path):
    with open(path) as fh:
        return [line.rstrip("\n") for line in fh if line.strip()]


def emitted_files(bep_path):
    """Return {path relative to the execution root: local path} for the files of GROUP only."""
    sets, queue = {}, []
    for line in read_lines(bep_path):
        event = json.loads(line)
        if "namedSetOfFiles" in event:
            sets[event["id"]["namedSet"]["id"]] = event["namedSetOfFiles"]
        for group in event.get("completed", {}).get("outputGroup", []):
            if group.get("name") == GROUP:
                queue += [s["id"] for s in group.get("fileSets", [])]

    files, seen = {}, set()
    while queue:
        set_id = queue.pop()
        if set_id in seen:
            continue
        seen.add(set_id)
        named_set = sets.get(set_id, {})
        queue += [s["id"] for s in named_set.get("fileSets", [])]
        for f in named_set.get("files", []):
            uri = urlparse(f.get("uri", ""))
            files["/".join(f.get("pathPrefix", []) + [f["name"]])] = unquote(uri.path) if uri.scheme == "file" else ""
    return files


def without_output_prefix(path):
    return OUTPUT_PREFIX.sub("", path)


def is_external(path):
    return without_output_prefix(path).startswith("external/")


def is_wanted(path, lang):
    return path.endswith(EXTENSIONS[lang])


def tree_has_wanted_file(root, lang):
    """A directory output that was not built cannot be inspected, so it counts as wanted."""
    if not os.path.isdir(root):
        return True
    return any(is_wanted(name, lang) for _, _, names in os.walk(root) for name in names)


def label_to_path(label):
    """`//pkg:dir/file.js (hash)` -> `pkg/dir/file.js`; None for labels of other repositories."""
    match = re.match(r"^@{0,2}//([^:]*):(\S+)", label)
    return "/".join(p for p in match.groups() if p) if match else None


def source_paths(path):
    """First-party paths in the output of `bazel cquery "kind('source file', ...)"`."""
    return {p for p in map(label_to_path, read_lines(path)) if p}


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--lang", choices=sorted(EXTENSIONS), required=True)
    for name in ("--bep", "--runfiles", "--sources", "--all-sources", "--target-sources",
                 "--exec-root"):
        parser.add_argument(name, required=True)
    parser.add_argument("--reviewed", help="file with `path<TAB>reason` lines for sources that are not needed")
    args = parser.parse_args(argv)

    emitted = emitted_files(args.bep)
    code = {p for p in emitted if is_wanted(p, args.lang)}
    if not code:
        print(f"ERROR\tthe {GROUP} group is empty or holds no {args.lang} files", file=sys.stderr)
        return 1

    errors, warnings, shipped, external_repos = [], [], set(), {}
    for line in read_lines(args.runfiles):
        kind, path = line.split("\t", 1)
        if kind == "D":
            if any(p.startswith(path + "/") for p in emitted) \
                    or not tree_has_wanted_file(os.path.join(args.exec_root, path), args.lang):
                continue
            if args.lang == "js" and is_external(path):
                external_repos[without_output_prefix(path).split("/")[1]] = path
            else:
                errors.append(f"shipped directory was not emitted: {path}")
            continue
        if not is_wanted(path, args.lang):
            continue
        if kind == "L":
            if path not in emitted:
                warnings.append(f"shipped only as a runfiles symlink, so endorctl does not get it: {path}")
            continue
        shipped.add(path)
        if args.lang == "js" and is_external(path):
            external_repos[without_output_prefix(path).split("/")[1]] = path
        elif path not in emitted:
            errors.append(f"shipped file was not emitted: {path}")

    for repo, example in sorted(external_repos.items()):
        warnings.append(f"endorctl drops JS files of external repository {repo}, for example {example}")

    reviewed = {}
    for line in read_lines(args.reviewed) if args.reviewed else []:
        path, _, reason = line.partition("\t")
        reviewed[path] = reason.strip()

    tool_sources = source_paths(args.all_sources) - source_paths(args.target_sources)
    shipped_paths = {without_output_prefix(p) for p in shipped}
    tool_files = set()
    for emitted_path in code:
        path = without_output_prefix(emitted_path)
        if path in shipped_paths or not (path in tool_sources or EXEC_OUTPUT.match(emitted_path)):
            continue
        if reviewed.get(path):
            print(f"REVIEWED\t{path}\t{reviewed[path]}")
        else:
            tool_files.add(path)
    errors += [f"build tool file was emitted: {p}" for p in sorted(tool_files)[:MAX_TOOL_ERRORS]]
    if len(tool_files) > MAX_TOOL_ERRORS:
        errors.append(f"{len(tool_files) - MAX_TOOL_ERRORS} more build tool files were emitted")

    known = code | shipped
    known_paths = {without_output_prefix(p) for p in known}
    known_stems = {os.path.splitext(p)[0] for p in known_paths}
    review = set()
    for label in read_lines(args.sources):
        path = label_to_path(label)
        if not path or not is_wanted(path, args.lang) or path in known_paths:
            continue
        stem, ext = os.path.splitext(path)
        if ext in (".ts", ".tsx", ".mts", ".cts") and stem in known_stems:
            continue
        if reviewed.get(path):
            print(f"REVIEWED\t{path}\t{reviewed[path]}")
            continue
        review.add(path)

    errors += [f"source file was neither shipped nor emitted, and has no reviewed reason: {p}" for p in review]
    for warning in sorted(set(warnings)):
        print(f"WARNING\t{warning}")
    for error in sorted(set(errors)):
        print(f"ERROR\t{error}", file=sys.stderr)
    print(f"# {len(code)} {args.lang} files emitted, {len(shipped)} shipped; {len(set(errors))} errors, "
          f"{len(set(warnings))} warnings", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
