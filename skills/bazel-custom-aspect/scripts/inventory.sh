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
bazel build "$TARGET" \
  --aspects="${DISCOVERY_PKG}:discover.bzl%discover" \
  --aspects_parameters="nonce=${RANDOM}${RANDOM}" \
  --output_groups=endor_discovery --nobuild 2>&1 \
  | grep -oE 'ENDOR_DISCOVERY\|kind=[a-z_]+\|name=[^|]+\|label=[^ ]+' \
  | sed 's/.*ENDOR_DISCOVERY|//' \
  | sort -u
