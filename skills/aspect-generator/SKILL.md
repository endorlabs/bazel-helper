---
name: aspect-generator
description: >-
  Builds Endor Labs custom Bazel SCA aspects so endorctl can resolve dependencies for rule classes
  it doesn't natively support, and optionally emit the call graph inputs for reachability (JavaScript
  only). Use when a `bazel`/`endorctl` scan fails to produce an SBOM for a
  target because its rule class is unsupported, when someone asks to "add aspect support for
  <rule>", "write a custom aspect", "support a custom Bazel rule in endorctl", "generate
  dependency_metadata for a Bazel rule", asks for an aspect that doesn't rely on
  `external_target_json`, wants reachability, call graphs or reachable functions for a custom Bazel
  rule or aspect (`endor_reachability_info`), or mentions `.endorctl/aspects/custom` — also when treating an
  open-source ruleset as custom.
---

# Building Endor Labs custom Bazel SCA aspects

endorctl scans a Bazel workspace by running an **aspect** on each target; the aspect emits a small
JSON file per node (purl + direct dependency edges) that endorctl collects via the Build Event
Protocol to build the dependency graph. endorctl ships aspects for common OSS rulesets (Go, Java,
Python, Scala, Swift, Rust, JS, TS). For anything else — an in-house rule, a fork, or an OSS rule
you want to treat as custom — it looks for a **custom aspect** at
`.endorctl/aspects/custom/{ecosystem}/{rule_class}/{rule_class}.bzl`. This skill builds those files.

Everything produced is **self-contained** (loads only from a small `common/` library this skill
installs in the workspace) and **independently `bazel test`-able** — which is why the aspect must
**never read `external_target_json`**: name, version, and edges all come from what the aspect sees
directly on the target.

## The endorctl contract (hard requirements)

endorctl will fail to find or run the aspect if any of these is violated. Full detail, rationale,
and the exact failure modes: `references/endorctl-contract.md` — **read it before authoring**.

1. **Path** — `custom/{ecosystem}/{rule_class}/{rule_class}.bzl`, exactly two levels under
   `custom/`; the rule-class dir and filename equal the rule class exactly (case-sensitive).
2. **Symbol** — a top-level `endor_resolve_dependencies = aspect(...)`.
3. **Params** — declare `ref` and `external_target_json` (+ `json_go_mod` for Go); Bazel errors on
   undeclared injected params. `external_target_json` is declared but never read.
4. **Output** — JSON into an output group literally named `endor_sca_info`, in a `depset` with the
   children's depsets as `transitive`; the filename must end `_resolved_dependencies.json`.
5. **Root node** — the scanned target's own node must always be emitted, or the scan hard-fails
   with `target node not found with labels ...`.
6. **Purl type ≠ directory name** — the purl type is one of `golang, maven, pypi, cargo, npm,
   swift`, chosen independently of the `{ecosystem}` directory.

Aspect scanning is opt-in: the files are only used by `endorctl scan --use-bazel
--use-bazel-aspects`. Mention this when handing off, or the aspect looks inert.

## Inputs

- **One Bazel target** to probe (e.g. `//services/api:server`) — enough to surface the rule class
  and its attributes. Do not probe `//...`.
- Aspects package root defaults to `@//.endorctl/aspects`. Only override if the user says their
  endorctl config points elsewhere — don't go hunting. **If it is overridden**, replace
  `.endorctl/aspects` in every path below *and* in the generated aspect's two `load()` statements;
  a stale load path fails with "must have a corresponding package".

## Workflow

### Phase 0 — Install the common library

Copy `assets/common/` to `.endorctl/aspects/custom/common/` if not present. These files
(`provider.bzl`, `utils.bzl`, `BUILD.bazel`, and `reachability.bzl` for Phase 3b) are reused verbatim by
every generated aspect.

### Phase 1 — Discover the rule class and its attributes

Copy `assets/discovery/` to `.endorctl/aspects/custom/_discovery/`, then run the probe:

```bash
bazel build <target> \
  --aspects=//.endorctl/aspects/custom/_discovery:discover.bzl%discover \
  --aspects_parameters=nonce=$RANDOM \
  --output_groups=endor_discovery --nobuild 2>&1 | grep ENDOR_DISCOVERY
```

`attr_aspects=["*"]` traverses every attribute edge (not just `deps`/`srcs`) and prints each node's
kind + `ctx.rule.attr`/`ctx.attr` dumps — the values give far more signal than `dir()`, which can't
enumerate custom providers. `--nobuild` stops after analysis (where the prints fire), so it's cheap.
`nonce` busts Bazel's analysis cache so re-runs re-emit. (`scripts/inventory.sh` sets it for you.)

**Check before continuing:** the output must contain at least one `ENDOR_DISCOVERY|kind=` line for
the target itself and one `ENDOR_DISCOVERY_RULE_ATTR` dump. If it is empty, re-run with a fresh
`nonce`; if still empty, stop and report the bazel error — do **not** classify from assumptions.

- **Identify the target's own rule class** — that's the one to support. The `*` traversal also
  surfaces dependency rule classes; note them but focus on the target's class.
- **Drop infrastructure classes** — `filegroup`, `genrule`, `alias`, `*_toolchain`,
  `config_setting`, proto scaffolding — they aren't packages.
- **Build the unique node inventory** — `scripts/inventory.sh <target> > /tmp/inventory.txt` dumps
  the dedup'd set of every node reached. This is your completeness ledger for Phase 4.

Keep `_discovery/` until the end of Phase 4, which uses it again.

### Phase 2 — Classify the attributes

For the target's rule class, decide which attribute (or the label) yields each field. See
`references/classification.md` for per-ecosystem heuristics, purl types, and the **diff-tested
caveats** — read them, they encode real failures observed against normal scans. You need:

- **package kinds** → `_PACKAGE_KINDS`: the rule kinds that are real packages (the target's kind
  plus the library/import/store kinds it reaches). Everything else is gated out or becomes bogus.
  Keep the target's own kind in this list — see contract requirement 5.
- **name** → an `importpath`/`crate_name`/`module_name` attr, a `maven_coordinates` tag, a `package`
  attr, or parsed from the label.
- **third-party kinds** → `_THIRD_PARTY_KINDS`: package kinds whose label is in the workspace although
  they are third-party. Needed for npm packages in rules_js; see `references/classification.md`.
- **version** → a `version`/`tag`/`commit`/`strip_prefix` attr, else the injected `ref` for
  first-party. If it lives only on a repository rule, use the injected map (`json_go_mod` for
  golang) or flag the gap.
- **coordinate check** → `_has_real_coordinate`: which attr or tag proves a node is a genuine
  package. Kind-gating alone lets tooling through (`rules_jvm_external` ships helpers as
  `java_binary`/`jvm_import`). An external node whose name came only from the label fallback is
  tooling — emit it hidden, not as a package.
- **dependency edges** → `_EDGE_ATTRS`: the attrs holding dependency labels across **every** kind in
  `_PACKAGE_KINDS` (`deps`, `embed`, `exports`, `runtime_deps`, store links, …). Missing one
  truncates the graph.
- **purl type** → the `_ECOSYSTEM` constant: `golang | maven | pypi | cargo | npm | swift`, from
  the table in `references/classification.md`. **Not** the ecosystem directory name.

If name/version genuinely live only in a custom provider you can't read, say so and stop — flag the
gap rather than guessing a wrong purl.

### Phase 3 — Author the aspect, BUILD, and test

From `assets/templates/`, generate into `.endorctl/aspects/custom/{ecosystem}/{rule_class}/`:

- `{rule_class}.bzl` from `rule.bzl` — fill in `_ECOSYSTEM` (the **purl type**), `_PACKAGE_KINDS`,
  `_THIRD_PARTY_KINDS`, the name/version expressions, `_has_real_coordinate`, and `_EDGE_ATTRS`. For
  golang also declare the `json_go_mod` attr **and** swap `_extract_version` for the `json_go_mod` walk-up, threading
  `ctx.attr.json_go_mod` in from `_impl` — declaring the attr alone leaves every external dep
  pinned to `ref`. Both `load()` paths must match wherever Phase 0 installed `common/`.
- `{rule_class}_test.bzl` from `rule_test.bzl` — assert the pure extraction functions produce the
  right purl/version from attribute values seen in Phase 1.
- `BUILD.bazel` from `BUILD.bazel` — the `exports_files` that makes the aspect label loadable, plus
  the test target. (There is no `bzl_library`; `exports_files` is what endorctl needs, and it works
  without bazel_skylib.)

**Skylib check**: the test uses `@bazel_skylib//lib:unittest.bzl`. Grep `MODULE.bazel` **and**
`WORKSPACE`/`WORKSPACE.bazel` for `bazel_skylib`. If present, emit the test. If absent, **skip the
test** — emit the aspect plus a BUILD file with the `load` and `test_suite` lines deleted — and tell
the user why.

### Phase 3b — Reachability (optional, JavaScript only)

Do this when the user asks for reachability or call graphs, also for an aspect that exists already. If
they asked only for SCA on a JavaScript rule, offer it in one line and do not add it.

**Read `references/reachability.md` first.** Its section 1 says whether endorctl will use the output at
all. For other languages it will not, and **Python is work in progress**: tell the user **before**
writing code, and stop. Otherwise fill the `OPTIONAL (reachability)` blocks of `rule.bzl`.
Without reachability, delete those blocks.

### Phase 4 — Verify

1. **Analysis + emit** — run the real aspect with BEP on, so the next step sees exactly what *this*
   build emitted (not stale `bazel-bin`):
   ```bash
   set -o pipefail   # or `tail` hides a failed build
   bazel build <target> \
     --aspects=//.endorctl/aspects/custom/{ecosystem}/{rule_class}:{rule_class}.bzl%endor_resolve_dependencies \
     --output_groups=endor_sca_info \
     --aspects_parameters=external_target_json={} --aspects_parameters=ref=local \
     --build_event_json_file=/tmp/bep.json --nobuild_event_json_file_path_conversion 2>&1 | tail -5
   ```
   (add `--aspects_parameters=json_go_mod={}` for golang.)
2. **Completeness/noise** — `python3 scripts/collect_bom.py /tmp/bep.json` lists every emitted node
   (`internal purl label`). It exits non-zero if nothing was collected, or if one package is reported
   both as first-party and as third-party. Read the `(empty)` rows: those nodes are hidden, and a real
   package among them is lost. Bogus purls
   (`pkg:maven/:launcher`) ⇒ kind gate or coordinate check too loose; far fewer nodes than expected
   ⇒ missing edge attr; uniform `@<ref>` versions on third-party ⇒ missing version source.
3. **Inventory diff** — the check that catches silent graph truncation. Print the difference, do
   not just assert it. Run `collect_bom.py` to a file and check its status first: piping it
   straight into `cut` discards the non-zero exit from step 2, and an empty collection then reports
   the whole inventory as dropped instead of failing.
   ```bash
   scripts/inventory.sh <target> | sed 's/.*label=//' | sort -u > /tmp/inv.txt
   python3 scripts/collect_bom.py /tmp/bep.json > /tmp/bom.tsv || {
     echo "collect_bom failed: nothing was emitted, fix that before reading the diff" >&2
     exit 1
   }
   cut -f3 /tmp/bom.tsv | sort -u > /tmp/emitted.txt
   comm -23 /tmp/inv.txt /tmp/emitted.txt     # reached but not emitted
   ```
   Show the user that `(inventory − emitted)` set with **one line of justification per label**. Any
   real dependency in there means widen `_PACKAGE_KINDS`, relax the coordinate check, or add an
   allowlist. Note every reachable node is emitted (non-package kinds hidden, with an empty purl).
   A correctly generated aspect leaves this set empty. A non-empty set means the probe reached a
   node the aspect never visited.
4. **Test** (if skylib found):
   `bazel test //.endorctl/aspects/custom/{ecosystem}/{rule_class}:{rule_class}_test`.
5. **(Optional) PackageVersion diff vs a normal scan** — scan once with the custom aspect and once
   with `custom/` renamed aside (OSS aspects), fetch each `PackageVersion`
   (`endorctl api get -r PackageVersion --uuid <id> -n <ns> -a <api> -o json`), then
   `python3 scripts/diff_pv.py custom.json oss.json` (exits non-zero when they differ).

6. **Reachability dry run** (required after Phase 3b):
   ```bash
   scripts/reachability_dry_run.sh <target> \
     //.endorctl/aspects/custom/{ecosystem}/{rule_class}:{rule_class}.bzl%endor_resolve_dependencies \
     js
   ```
   **It fails hard.** On a non-zero exit, stop: tell the user which step failed, the evidence, what it
   means for a scan, and whether SCA alone still builds. Do not hand off reachability until the whole dry
   run passes, and never weaken the check to get there. endorctl itself hides this failure by building
   again with SCA only, so nobody else will report it. Fixes: `references/reachability.md`, section 5.

7. **Clean up** — delete `.endorctl/aspects/custom/_discovery/`. It is a probe, not a deliverable.

At hand-off, give a scan command that names the target with `--bazel-include-targets=<target>`. By default
endorctl looks for `py_binary` and `java_binary` targets only, and skips every other rule class.

When reachability passed, the scan also needs `--bazel-beta-features` and no `--quick-scan`.

Always show the user the exact `bazel` commands and confirm before running — they execute in the
user's workspace.
