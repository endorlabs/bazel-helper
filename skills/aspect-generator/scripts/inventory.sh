#!/usr/bin/env bash
# Run the Endor discovery probe on a single Bazel target and print the UNIQUE node inventory,
# one "kind=…|name=…|label=…" line per distinct node reached by the `*` traversal.
#
# This is the completeness ledger (see references/classification.md "Unique node inventory"):
# in Phase 4 you diff its label set against the labels the real aspect emitted, so any legit
# node gated out by mistake is visible rather than silently dropped.
#
# Usage: scripts/inventory.sh <bazel-target> [discovery-package]
#   discovery-package defaults to //.endorctl/aspects/custom/_discovery
set -euo pipefail
TARGET="${1:?usage: inventory.sh <bazel-target> [discovery-package]}"
DISCOVERY_PKG="${2:-//.endorctl/aspects/custom/_discovery}"

# --nobuild: the print()s fire in the analysis phase, so no actions run (cheap on big targets).
# nonce=$RANDOM busts Bazel's analysis cache so the prints re-fire even on an already-analyzed target.
# Keep the build log so a failing probe reports the actual Bazel error instead of printing
# nothing: with `set -o pipefail`, piping bazel straight into grep turns any failure (and any
# successful-but-empty run) into a silent non-zero exit.
# The template needs trailing X's: GNU mktemp rejects one without them, which under `set -e`
# aborts the script before bazel runs. BSD mktemp accepts it, so the gap only shows on Linux.
LOG="$(mktemp "${TMPDIR:-/tmp}/endor-discovery.XXXXXX")"
trap 'rm -f "$LOG"' EXIT

if ! bazel build "$TARGET" \
  --aspects="${DISCOVERY_PKG}:discover.bzl%discover" \
  --aspects_parameters="nonce=${RANDOM}${RANDOM}" \
  --output_groups=endor_discovery --nobuild >"$LOG" 2>&1; then
  echo "inventory.sh: the discovery probe failed; bazel output follows." >&2
  cat "$LOG" >&2
  exit 1
fi

# The kind field is NOT restricted to [a-z_]: real rule kinds contain digits and capitals
# (py3_image, Fileset). Constraining it would drop those nodes from the ledger silently, which
# defeats the point -- a dropped node is then absent from both sides of the Phase-4 diff.
# The label is normalized to the `@@//` form here, because the Phase-4 diff compares this ledger
# against `original_label` in the emitted JSON, which the aspect passes through
# normalize_label_str. Bazel prints workspace labels as `//x` or `@//x` outside bzlmod, so without
# this every internal node would look like a drop and bury the real ones.
COUNT=0
if OUT="$(grep -oE 'ENDOR_DISCOVERY\|kind=[^|]+\|name=[^|]+\|label=[^ ]+' "$LOG" \
  | sed 's/.*ENDOR_DISCOVERY|//' \
  | sed -e 's#|label=@//#|label=@@//#' -e 's#|label=//#|label=@@//#' \
  | sort -u)" && [ -n "$OUT" ]; then
  printf '%s\n' "$OUT"
  COUNT=$(printf '%s\n' "$OUT" | wc -l | tr -d ' ')
fi

if [ "$COUNT" -eq 0 ]; then
  echo "inventory.sh: the probe built cleanly but emitted no ENDOR_DISCOVERY lines." >&2
  echo "  Re-run with a fresh nonce; check the probe is installed at ${DISCOVERY_PKG}." >&2
  exit 1
fi
echo "# ${COUNT} unique nodes reached" >&2
