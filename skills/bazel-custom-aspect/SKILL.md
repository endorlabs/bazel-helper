---
name: bazel-custom-aspect
description: >-
  Builds Endor Labs custom Bazel SCA aspects so endorctl can resolve dependencies for rule classes
  it doesn't natively support. Use when a `bazel`/`endorctl` scan fails to produce an SBOM for a
  target because its rule class is unsupported, when someone asks to "add aspect support for
  <rule>", "write a custom aspect", "support a custom Bazel rule in endorctl", "generate
  dependency_metadata for a Bazel rule", or mentions `.endorctl/aspects/custom` — also when treating
  an open-source ruleset as custom. Discovers a rule class's attributes via a `*`-traversing probe
  aspect on a single target, classifies which attributes carry the package name/version/dependency
  edges, then writes self-contained, independently-testable aspect files that plug into endorctl
  without relying on `external_target_json`.
---

# Building Endor Labs custom Bazel SCA aspects

## What this skill does and why it exists

endorctl scans Bazel workspaces by applying an **aspect** to each scannable target. The aspect
walks the build graph, reads each node's attributes, and emits a small JSON file
(`*_resolved_dependencies.json`) describing that node's package URL (purl) and its direct
dependency edges. endorctl collects those files via the Build Event Protocol and assembles the
dependency graph.

endorctl ships aspects for the common open-source rulesets (Go, Java, Python, Scala, Swift, Rust,
JS, TS). For **anything else** — an in-house rule, a fork, or even an OSS rule you want to treat
as custom — endorctl looks for a **custom aspect** at:

```
.endorctl/aspects/custom/{ecosystem}/{rule_class}/{rule_class}.bzl
```

This skill builds those files. Everything it produces is **self-contained** (it loads only from a
small `common/` library this skill also installs in the workspace) and **independently testable**
as a Bazel test. That independence is also why the generated aspect must **never** read the
`external_target_json` parameter to resolve metadata — all of name, version, and dependency edges
come from what the aspect can see directly on the target (its own attributes, its label, or
providers).

Read `references/endorctl-contract.md` before authoring — it is the source of truth for the hard
requirements. Read `references/classification.md` when deciding which attribute feeds the purl.

## The non-negotiable contract with endorctl

These are not style choices — endorctl will fail to find or run the aspect if any is violated:

1. **File path**: `.endorctl/aspects/custom/{ecosystem}/{rule_class}/{rule_class}.bzl`. The
   directory name `{rule_class}` and the filename must equal the Bazel rule class exactly
   (endorctl computes the aspect file as `{rule_class}.bzl`).
2. **Exported symbol**: the file must define a top-level `endor_resolve_dependencies = aspect(...)`
   (endorctl invokes `...{rule_class}.bzl%endor_resolve_dependencies`).
3. **Declared parameters**: endorctl always injects `--aspects_parameters=external_target_json=...`
   and `ref=...`, and — only when the ecosystem directory is `golang` — `json_go_mod=...`. Bazel
   errors on an *undeclared* aspect parameter, so the aspect's `attrs` must declare `ref`,
   `log_level`, `external_target_json` (and `json_go_mod` for golang). `external_target_json` is
   declared **but never read**.
4. **Output**: write the JSON into an output group literally named `endor_sca_info`, returned in a
   `depset`, alongside the transitive dependency files so endorctl can collect the whole subtree.
5. **`{ecosystem}`** is one of: `golang`, `java`, `python`, `scala`, `rust`, `javascript`, `swift`
   (this drives endorctl's language/purl-type mapping).

## Inputs

- **A single Bazel target** to probe (e.g. `//services/api:server`). Single target is enough to
  surface the rule class and its attributes — do not probe `//...`.
- The aspects package root defaults to **`@//.endorctl/aspects`**. Only override it if the user
  explicitly says their endorctl config points elsewhere — do not go hunting for it or ask.

## Workflow

### Phase 0 — Install the shared common library

Copy `assets/common/` to `.endorctl/aspects/custom/common/` if not already present. These three
files (`provider.bzl`, `utils.bzl`, `BUILD.bazel`) are reusable verbatim across every custom rule
and are what each generated aspect loads. They are self-contained.

### Phase 1 — Discover the rule class and its attributes

Copy `assets/discovery/` to `.endorctl/aspects/custom/_discovery/`, then run the probe aspect on
the target. The probe uses `attr_aspects = ["*"]` (traverses **every** attribute edge, not just
`deps`/`srcs`) and prints, for each visited node, its rule kind plus full `dir(ctx.rule.attr)`,
`ctx.rule.attr`, and `ctx.attr` dumps — the printed structs reveal attribute *values* and give far
more signal than `dir()` alone, which matters because Starlark cannot enumerate a rule's custom
providers.

```bash
bazel build <target> \
  --aspects=//.endorctl/aspects/custom/_discovery:discover.bzl%discover \
  --aspects_parameters=nonce=$RANDOM \
  --output_groups=endor_discovery --nobuild 2>&1 | grep ENDOR_DISCOVERY
```

`--nobuild` stops after the analysis phase, where the `print()`s already fire — so discovery
doesn't execute any actions and stays cheap even on a large target. The `nonce` param busts Bazel's
analysis cache: prints only re-emit on fresh analysis, so without a changing nonce a re-run on an
already-analyzed target shows nothing. (`scripts/inventory.sh` sets it for you.)

The lines are prefixed `ENDOR_DISCOVERY` so they're easy to isolate from build noise. Then:

- **Identify the target's own rule class** — that's the one to support. The `*` traversal also
  surfaces dependency rule classes; note them but focus on the target's class.
- **Drop infrastructure classes** — `filegroup`, `genrule`, `alias`, `*_toolchain`,
  `config_setting`, proto scaffolding, etc. They aren't packages.
- **Build the unique node inventory** — run `scripts/inventory.sh <target>` to dump the dedup'd set
  of every node reached (`kind=…|name=…|label=…`, keyed by label). This is your completeness ledger:
  in Phase 4 you diff it against what the aspect actually emitted, so a legit node gated out by
  mistake is *visible* rather than silently dropped. See `references/classification.md` → "Unique
  node inventory".

This automates the manual "dummy aspect + print lines, identify a rule, exclude it, repeat" loop.

### Phase 2 — Classify the attributes

For the target's rule class, decide which attribute (or the label itself) yields each field. See
`references/classification.md` for ecosystem heuristics, purl formats, and the **diff-tested
caveats** (kind noise, edge under-collection, wrong versions) — read those, they encode real
failures observed against normal scans. You need:

- **package kinds** — `attr_aspects=["*"]` runs the impl on *every* reachable node, so list the
  rule kinds that are real packages (the target's kind PLUS the library/import/store kinds it
  reaches, e.g. `go_library`, `jvm_import`, `npm_package_store`) into `_PACKAGE_KINDS`. Everything
  else (toolchains, `filegroup`, `cc_*`, scaffolding) is gated out, or it becomes bogus packages.
- **name** — the package name (an `importpath`/`crate_name`/`module_name` attr, a `maven_coordinates`
  tag, a `package` attr, or parsed from the label/repo name).
- **version** — a `version`/`tag`/`commit`/`strip_prefix` attr or a `maven_coordinates`/`package`
  version, else the injected `ref` for first-party targets. If the version lives only on a
  repository rule (e.g. Go modules), use the injected map (`json_go_mod` for golang) or flag the gap.
- **dependency edges** — the attribute(s) holding dependency labels, covering **every** kind in
  `_PACKAGE_KINDS` (`deps`, `embed`, `exports`, `runtime_deps`, store links, …). Missing one
  silently truncates the graph. These become the `dependencies` list.
- **ecosystem** — pick the `{ecosystem}` directory + purl type from the rule's language.

If name/version genuinely live only in a custom provider you cannot read, say so plainly and stop
rather than guessing — flag the gap so the user can supply the mapping.

### Phase 3 — Author the aspect, BUILD, and test

From `assets/templates/`, generate into `.endorctl/aspects/custom/{ecosystem}/{rule_class}/`:

- `{rule_class}.bzl` from `rule.bzl` — fill in `_PACKAGE_KINDS` (the kind gate), the name/version
  expressions, `_EDGE_ATTRS`, the ecosystem constant, and (golang only) the extra `json_go_mod`
  attr declaration.
- `{rule_class}_test.bzl` from `rule_test.bzl` — assert the pure extraction functions produce the
  right purl/version from representative attribute values seen in Phase 1.
- `BUILD.bazel` from `BUILD.bazel` — the `bzl_library` for the aspect plus the test target.

Skylib note: the test uses `@bazel_skylib//lib:unittest.bzl`. Check availability — grep
`MODULE.bazel` (bzlmod) **and** `WORKSPACE`/`WORKSPACE.bazel` for `bazel_skylib`. If present, emit
the test and its target. If absent, **skip the test** (still emit the aspect + BUILD) and tell the
user the test was omitted because skylib isn't in their workspace.

### Phase 4 — Verify

1. **Analysis check** — run the real aspect with the Build Event Protocol on, so the next step
   sees exactly what *this* build emitted (not stale `bazel-bin` files):
   ```bash
   bazel build <target> \
     --aspects=//.endorctl/aspects/custom/{ecosystem}/{rule_class}:{rule_class}.bzl%endor_resolve_dependencies \
     --output_groups=endor_sca_info \
     --aspects_parameters=external_target_json={} --aspects_parameters=ref=local \
     --build_event_json_file=/tmp/bep.json --nobuild_event_json_file_path_conversion 2>&1 | tail -5
   ```
   (add `--aspects_parameters=json_go_mod={}` for golang.)
1a. **Completeness/noise check** — `python3 scripts/collect_bom.py /tmp/bep.json` lists every emitted
   node (`internal  purl  label`). Read the purls: bogus entries like `pkg:maven/:launcher` mean the
   kind gate is too loose (tighten `_PACKAGE_KINDS` / require a coordinate); far fewer nodes than the
   graph should have means an edge attr is missing (extend `_EDGE_ATTRS`); uniform `@<ref>` versions
   on third-party deps mean the version source is missing (golang `json_go_mod` note). Then **diff
   the Phase-1 inventory against the emitted labels** — `scripts/inventory.sh <target>` gives the
   full node set, `collect_bom.py`'s third column gives the emitted set; review everything in
   `(inventory − emitted)` to confirm each was deliberately skipped and no legit package was dropped.
2. **Test** — if skylib was found:
   `bazel test //.endorctl/aspects/custom/{ecosystem}/{rule_class}:{rule_class}_test`.
3. **(Optional) Rigorous PackageVersion diff vs a normal scan** — to prove the aspect reproduces
   the built-in OSS result: run an endorctl scan with the custom aspect present and again with the
   `custom/` dir renamed aside (so OSS aspects are used), fetch each `PackageVersion`
   (`endorctl api get -r PackageVersion --uuid <id> -n <ns> -a <api> -o json`), then
   `python3 scripts/diff_pv.py custom.json oss.json`. It diffs `resolved_dependencies`,
   `unresolved_dependencies`, and the dependency graph.

Always show the user the exact `bazel` commands and confirm before running — they execute in the
user's workspace.
