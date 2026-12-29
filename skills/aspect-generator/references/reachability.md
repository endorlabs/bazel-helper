# Reachability: call graph inputs from a custom aspect

endorctl builds a call graph from the source files of a target and of its dependencies. For JavaScript
it reads them from a second output group of the same aspect, `endor_reachability_info`.

## Contents

- [1. Will endorctl use it?](#1-will-endorctl-use-it)
- [2. Contract](#2-contract)
- [3. Classify the attributes](#3-classify-the-attributes)
- [4. Fill the template](#4-fill-the-template)
- [5. Dry run](#5-dry-run)
- [6. Scan flags and failures](#6-scan-flags-and-failures)

## 1. Will endorctl use it?

Answer this **before** you write code.

| Directory under `custom/` | Rule class | Result | What to do |
|---|---|---|---|
| `javascript` | any | Call graph, endorctl v1.7.1302 or later | Continue |
| `python` | any | **Work in progress**, not supported by this skill yet | Say this, and stop |
| `golang`, `java`, `scala`, `kotlin` | any | endorctl uses its own build path | Explain, and stop |
| `rust`, `swift` | any | No call graph in Bazel scans | Explain, and stop |

## 2. Contract

- Return `endor_reachability_info` in the same `OutputGroupInfo` as `endor_sca_info`.
- Never add reachability fields to the SCA JSON. endorctl rejects unknown fields and the scan fails.
- **Every** visited node returns the group, hidden ones too. A node without it cuts off all files below.
- Emit only real files, in unflattened depsets.

**JavaScript:** the default outputs and runfiles of the target, plus the group of its runtime
dependencies. endorctl drops files of external repositories. rules_js links npm packages into the main
repository, so it is not affected. A rule that reads npm packages from an external repository gets a call
graph of first-party code only. Tell the user when the dry run prints that warning for an npm repository.

## 3. Classify the attributes

Use the Phase 1 dump.

- `_RUNTIME_ATTRS`: attributes that lead to code the target **runs**, for every kind on the way there,
  wrappers included. Typical: `deps`, `data`, `srcs`, `src`, `binary`, `entry_point`.
  - Not `*`: compilers and toolchains would enter the call graph.
  - Not a code generator, bundler or other build tool, also if it is written in JavaScript or Python. The
    dry run finds one with `cfg = "exec"`. One with `cfg = "target"` it cannot find, so check those yourself.
  - Not a copy of `_EDGE_ATTRS`: an edge can matter for the SBOM and ship no code.

## 4. Fill the template

1. Install `common/reachability.bzl` and the new `common/BUILD.bazel`. In a workspace with an older
   `common/`, copy these two files. Do not overwrite a file that the user changed without asking.
2. Uncomment **all** `OPTIONAL (reachability)` blocks of `rule.bzl`.
   The new `return` replaces the last one. Without reachability, delete all of these blocks.
3. If the workspace has bazel_skylib, add `{rule_class}_reachability_test.bzl` from
   `assets/templates/reachability_test.bzl`, and its two lines in `BUILD.bazel`.

**An aspect that exists already:** add only these blocks. Do not touch its filled SCA parts, and confirm
that `collect_bom.py` prints the same nodes before and after.

## 5. Dry run

endorctl hides a reachability failure: it builds again with SCA only, and the scan passes without a call
graph. So the dry run is required, and it fails hard:

```bash
scripts/reachability_dry_run.sh <target> \
  //.endorctl/aspects/custom/{ecosystem}/{rule_class}:{rule_class}.bzl%endor_resolve_dependencies \
  js
```

It needs `assets/discovery/` installed as `_discovery`. It uploads nothing and needs no endorctl. It does
build the real outputs of the target.

**If it exits non-zero, stop.** Do not give the scan command and do not say that reachability works. Tell
the user:

1. which step failed, with the error or the missing files
2. what it means for a scan: no call graph, or reachable functions reported as unreachable
3. whether SCA alone still builds. The script prints this when the build step fails

Then fix the cause and run the **whole** dry run again. If the cause is in the user's workspace, for
example a target that does not build, ask them. Never edit the script, drop the reachability block, or
invent a reason to get a pass.

| Message | Fix |
|---|---|
| `shipped file was not emitted` | Add the attribute that leads to it to `_RUNTIME_ATTRS`. |
| `source file was neither shipped nor emitted` | The same. If the target really does not need the file, see below |
| `build tool file was emitted` | Remove the attribute that leads to the tool from `_RUNTIME_ATTRS`. Its generated files stay, because the target ships them |
| `group is empty` | The `return` block is missing, or the kind holds its files in a provider only |

**Sources that are not needed.** Some source files are below a target but not part of its code, such as a
build script. Write one line `path<TAB>reason` for each to a file and run again with `REVIEWED=<file>`.
The same works for a build tool file that the target really runs but does not ship.
Show the user this list. Each reason must come from the BUILD files, not from a guess.

## 6. Scan flags and failures

```
endorctl scan --use-bazel --use-bazel-aspects --bazel-beta-features \
  --bazel-include-targets=<target>
```

`--quick-scan` turns call graphs off. The build takes longer, because the group builds real outputs.

| Symptom | Likely cause |
|---|---|
| `Retry the aspect build without call graph inputs` | The real outputs of the target do not build |
| `unable to find the call graph inputs of bazel target` (JS) | The retry above |
| `is not on PATH` (JS) | The TypeScript engine is not installed |
| No call graph and no error | Target not named, quick scan, no beta flag, old endorctl, or a limit from section 1 |

`ENDOR_SCAN_RETAIN_BAZEL_ASPECT_FILES=true` keeps the temporary folders for debugging.
