#!/usr/bin/env bash
# Dry run of the reachability output of a generated aspect. Fails hard.
#
# endorctl hides this failure: when a build with the reachability group fails, it builds again with SCA
# only and the scan passes without a call graph. This script does the same build with NO second try, and
# then checks that every file the target ships was emitted, and no file of a build tool. It uploads nothing and needs no endorctl.
#
# Usage: scripts/reachability_dry_run.sh <target> <aspect> js [bazel build flags...]
#   <aspect>       //.endorctl/aspects/custom/javascript/acme_js_binary:acme_js_binary.bzl%endor_resolve_dependencies
#   DISCOVERY_PKG  package of the runfiles probe, default //.endorctl/aspects/custom/_discovery
#   REVIEWED       file with `path<TAB>reason` lines, for source files that the target does not need,
#                  or build tool files that it really runs
#
# Exit status: 0 only if every step passed.
set -euo pipefail

usage="usage: reachability_dry_run.sh <target> <aspect> js [bazel build flags...]"
TARGET="${1:?$usage}"
ASPECT="${2:?$usage}"
LANGUAGE="${3:?$usage}"
shift 3
case "$LANGUAGE" in
  js) ;;
  python) echo "reachability_dry_run.sh: Python reachability is work in progress" >&2; exit 2 ;;
  *) echo "$usage" >&2; exit 2 ;;
esac

DISCOVERY_PKG="${DISCOVERY_PKG:-//.endorctl/aspects/custom/_discovery}"
SCRIPTS="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/endor-dry-run.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

fail() { # <step> <log file> <likely cause>
  {
    echo
    echo "DRY RUN FAILED at step: $1"
    tail -n 40 "$2"
    echo
    echo "Likely cause: $3"
    echo "Do not hand off reachability for $TARGET until the dry run passes."
  } >&2
  exit 1
}

aspect_build() { # <output groups> <bep file> [flags...]
  local groups="$1" bep="$2"
  shift 2
  bazel build "$TARGET" \
    --aspects="$ASPECT" --output_groups="$groups" \
    --aspects_parameters=external_target_json={} --aspects_parameters=ref=local \
    --build_event_json_file="$bep" --nobuild_event_json_file_path_conversion \
    --remote_download_outputs=all --color=no --noshow_progress "$@"
}

echo "1/4 aspect build with both output groups"
if ! aspect_build endor_sca_info,endor_reachability_info "$WORK/bep.json" "$@" >"$WORK/build.log" 2>&1; then
  if aspect_build endor_sca_info "$WORK/sca.json" "$@" >/dev/null 2>&1; then
    cause="SCA alone builds, so a scan would pass and silently have no call graph. The group builds the real outputs of the target, so check that the target itself builds."
  else
    cause="SCA alone fails too, so the aspect or the target is broken, not only reachability."
  fi
  fail "aspect build" "$WORK/build.log" "$cause"
fi
python3 "$SCRIPTS/collect_bom.py" "$WORK/bep.json" >/dev/null 2>"$WORK/bom.log" ||
  fail "SCA output" "$WORK/bom.log" "The aspect returned no endor_sca_info files, or marks one package as first-party and as third-party (_THIRD_PARTY_KINDS)."

echo "2/4 shipped files"
bazel build "$TARGET" --aspects="$DISCOVERY_PKG:runfiles.bzl%runfiles" --output_groups=endor_runfiles \
  --build_event_json_file="$WORK/runfiles.json" --nobuild_event_json_file_path_conversion \
  --remote_download_outputs=all --color=no --noshow_progress "$@" >"$WORK/runfiles.log" 2>&1 ||
  fail "runfiles probe" "$WORK/runfiles.log" "The probe is not installed at $DISCOVERY_PKG. Copy assets/discovery/ there."
python3 - "$WORK/runfiles.json" >"$WORK/runfiles.txt" 2>"$WORK/runfiles.log" <<'PY' ||
import json, sys
from urllib.parse import unquote, urlparse
found = False
for line in open(sys.argv[1]):
    for f in json.loads(line).get("namedSetOfFiles", {}).get("files", []):
        if f["name"].endswith(".endor_runfiles.txt"):
            found = True
            sys.stdout.write(open(unquote(urlparse(f["uri"]).path)).read())
sys.exit(0 if found else "the probe wrote no file")
PY
  fail "runfiles probe" "$WORK/runfiles.log" "The probe output was not found in the build events."

echo "3/4 source files"
source_query() { # <output file> <bazel flags...>
  local out="$1"
  shift
  bazel cquery "kind('source file', deps($TARGET))" --color=no --noshow_progress "$@" \
    >"$out" 2>"$WORK/sources.log" ||
    fail "source query" "$WORK/sources.log" "bazel cquery failed for the target."
}
source_query "$WORK/sources.txt" --notool_deps --noimplicit_deps "$@"
# The difference between these two is what only a build tool needs. Implicit dependencies stay in both,
# because the default of a private attribute can be runtime code.
source_query "$WORK/all_sources.txt" --tool_deps --implicit_deps "$@"
source_query "$WORK/target_sources.txt" --notool_deps --implicit_deps "$@"
EXEC_ROOT="$(bazel info execution_root 2>"$WORK/info.log")" ||
  fail "bazel info" "$WORK/info.log" "bazel info failed."

echo "4/4 completeness"
if ! python3 "$SCRIPTS/collect_reachability.py" --lang "$LANGUAGE" \
  --bep "$WORK/bep.json" --runfiles "$WORK/runfiles.txt" --sources "$WORK/sources.txt" \
  --all-sources "$WORK/all_sources.txt" --target-sources "$WORK/target_sources.txt" \
  --exec-root "$EXEC_ROOT" ${REVIEWED:+--reviewed "$REVIEWED"} 2>"$WORK/check.log"; then
  cause="An attribute that leads to runtime code is missing from _RUNTIME_ATTRS."
  if grep -q 'build tool file' "$WORK/check.log"; then
    tool="_RUNTIME_ATTRS holds an attribute that leads to a build tool."
    if grep -qE '^ERROR' <(grep -v 'build tool file' "$WORK/check.log"); then cause="$tool $cause"; else cause="$tool"; fi
  fi
  fail "completeness" "$WORK/check.log" "$cause"
fi
cat "$WORK/check.log"
echo "DRY RUN PASSED for $TARGET"
