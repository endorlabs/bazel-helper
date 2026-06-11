# Classifying a rule class's attributes

After Phase-1 discovery you have, for the target's rule class, the attribute names and their
printed values. The job here is to decide which signal produces each part of the purl and the
dependency edges. There is no universal mapping — rules name things differently — so reason from
the values you actually saw, using the patterns below as a starting point.

**Contents**
- What you're extracting
- Name attribute, by ecosystem
- Version attribute, by pattern
- Dependency-edge attributes
- Ecosystem → purl type
- golang versioning via `json_go_mod`
- Diff-tested caveats (kind noise, edge under-collection, wrong versions; unique node inventory)
- When you can't classify

## What you're extracting

| purl part      | where it usually lives                                                     |
|----------------|-----------------------------------------------------------------------------|
| **name**       | an explicit name attribute, else parsed from the label/repo name            |
| **version**    | an explicit version attribute, else the injected `ref` for first-party code |
| **edges**      | one or more label-list attributes pointing at dependencies                  |
| **internal**   | the label form: `//`/`@//`/`@@//` ⇒ first-party; `@repo//` ⇒ external        |

`internal` is handled for you by `is_internal_target(label_str)` in the common library — you
rarely need to override it.

## Name attribute, by ecosystem (common patterns)

- **golang**: `importpath` (the canonical Go import path). First-party `go_library`/`go_binary`
  often have it; if not, fall back to the label.
- **rust**: `crate_name`, else `name`.
- **python**: `module_name` / `imports`, often just the target name; the distribution name may
  only appear on the `whl_library`/`pip` rule (external — may be out of reach for a pure aspect).
- **java / scala**: the Maven coordinate (`group:artifact`) usually lives on the import rule
  (`jvm_import` / `maven_install`), so for first-party `*_library` the label is the name and the
  purl version is `internal`/`ref`.
- **javascript / swift**: `package_name` / module name attr, else the label.

When no attribute carries the name, use the label — `_name_from_label` in the template takes the
last label segment, which is a reasonable default for first-party targets.

## Version attribute, by pattern

- Explicit: `version`, `tag`, `commit`, `sha256`-adjacent `strip_prefix` (often encodes
  `name-1.2.3`), `revision`.
- **First-party targets normally have no version** — use the injected `ref` (the scan's git ref).
  This mirrors how the OSS aspects mark workspace code: `version = "internal"` or the `ref`.
- If a version is embedded in `strip_prefix` like `foo-1.2.3`, parse the trailing semver-ish
  portion. Add a small pure helper and a test case for it rather than inlining fragile slicing.

## Dependency-edge attributes

List every attribute whose printed value is a list of labels pointing at things you'd consider
dependencies. Typical: `deps`, `embed`, `compilers`, `exports`, `runtime_deps`, `srcs` (when srcs
are targets, not files), `data` (sometimes). Put them all in `_EDGE_ATTRS`.

Two distinct concerns, handled separately in the template:
- **Graph edges** (the `dependencies` field) come only from `_EDGE_ATTRS` — be selective so the
  graph reflects real package dependencies.
- **Transitive file collection** sweeps *all* attributes (`collect_files_from_all_attrs`) so no
  child's JSON is dropped even if it hangs off an unusual edge. Over-collecting files is harmless;
  under-collecting truncates the graph.

## Ecosystem → purl type

`_ECOSYSTEM` is both the directory name and the purl type, so:

| ecosystem dir | purl type | example purl                          |
|---------------|-----------|---------------------------------------|
| `golang`      | `golang`  | `pkg:golang/github.com/x/y@v1.2.3`    |
| `rust`        | `cargo`   | `pkg:cargo/serde@1.0.0`               |
| `python`      | `pypi`    | `pkg:pypi/requests@2.31.0`            |
| `java`/`scala`| `maven`   | `pkg:maven/com.google.guava/guava@33` |
| `javascript`  | `npm`     | `pkg:npm/lodash@4.17.21`              |
| `swift`       | `swift`   | `pkg:swift/Alamofire@5.8.0`           |

(`create_purl` takes the ecosystem string directly; for maven the name is conventionally
`group/artifact`.)

## golang versioning via `json_go_mod` (not a side channel)

The golang ecosystem is special: a Go `go_library`/`go_binary` carries its **name** in the
`importpath` attribute (visible on first-party *and* gazelle-generated external targets, so no
`external_target_json` is needed for the name), but **not** its version — the module version lives
on the repository rule. endorctl injects the go.mod module→version map as the `json_go_mod`
parameter for golang, which is allowed (it is not `external_target_json`). Resolve the version by
walking the import path up to a module key:

```python
def _version_from_go_mod(name, json_go_mod, ref):
    if not name or not json_go_mod or json_go_mod == "{}":
        return ref  # first-party or unmapped → use the injected ref
    data = json.decode(json_go_mod)
    parts = name.split("/")
    for i in range(len(parts), 0, -1):
        module_path = "/".join(parts[:i])
        if module_path in data:
            return data[module_path]
    return ref
```

For golang, also declare the `json_go_mod` attr (see the contract), set `_EDGE_ATTRS` to
`["embed", "deps", "compilers"]` (a go_binary's package hangs off `embed`, not `deps`), and use
`ref` directly for internal targets. Other ecosystems whose version is only on a repository rule
should treat that as an unresolvable gap (below) unless an equivalent injected map exists.

## Diff-tested caveats (validated against normal endorctl scans)

Running both a custom-aspect scan and a normal OSS-aspect scan and diffing the resulting
`PackageVersion` objects (`resolved_dependencies` + dependency graph) surfaced three failure modes.
Design every generated aspect to avoid them:

1. **Kind noise (over-collection).** `attr_aspects=["*"]` runs the impl on *every* reachable node —
   toolchains, `cc_*`, `filegroup`, launchers, internal scaffolding. Without a kind gate these get
   emitted as bogus packages (a java_binary scan produced `mvn://:launcher`, `mvn://:malloc`,
   `mvn://:current_cc_toolchain`, … — 17 fake deps vs the OSS scan's 3 real ones). Fix: populate
   `_PACKAGE_KINDS` with only the real package kinds and gate the impl (the template does this) —
   this alone cut the java example from 20 nodes to 7.

   **Coordinate-required follow-up.** Kind-gating isn't always sufficient: some nodes share a real
   package kind yet aren't packages (e.g. `rules_jvm_external` ships its `AddJarManifestEntry` and
   `zip` helpers as `java_binary`/`jvm_import` targets). They leak because they pass the kind gate.
   The reliable signal is the *coordinate itself*: an external-repo node with no real coordinate
   (no `maven_coordinates` tag, no `package`/`version` attr — i.e. the name only came from the
   label fallback) is tooling, not a dependency — skip it. Adding this check took the java example
   from 7 down to 4, exactly matching the OSS scan (`asm@9.8`, `javassist@3.29.2-GA`, plus the two
   first-party nodes). Rule of thumb: emit a node only when it's first-party OR carries a genuine
   coordinate; pass everything else through (collect its children's files, emit no node).

2. **Edge under-collection (incompleteness).** If `_EDGE_ATTRS` misses an attribute that links
   transitive nodes, the graph silently truncates. A js_binary scan resolved 13 deps where the OSS
   scan found 89 — the npm transitive packages hang off `npm_package_store` link attrs the custom
   aspect didn't traverse. Fix: derive `_EDGE_ATTRS` from the dep-carrying attrs of *every* kind in
   `_PACKAGE_KINDS`, then verify (below).

3. **Wrong versions (side-channel gap).** When the version isn't on the target, falling back to
   `ref` produces uniformly wrong versions. A go_binary scan pinned all 220 externals to `@main`
   instead of real versions (`mergo@v1.0.2`, …) because `json_go_mod` was empty. Fix: use the
   golang `json_go_mod` walk-up (above); for ecosystems with no on-target version and no injected
   map, flag the gap rather than emitting `@ref`.

**Verify before declaring done.** Compare node counts: the number of `*_resolved_dependencies.json`
files emitted should match the package nodes you expect, and resolved-dependency count should be in
the same ballpark as a normal scan. A large gap means under-collection (low) or kind noise (high).

**Unique node inventory (guard against dropping legit nodes).** Gating by kind and coordinate is
heuristic, so it can wrongly exclude a legitimate package. Before finalizing, build the full
deduplicated inventory of every node the `*` traversal reached — keyed by label (unique), with
`ctx.label.name` for readability — from the discovery output:

```bash
grep '^.*ENDOR_DISCOVERY|kind=' discovery.log | sed 's/.*ENDOR_DISCOVERY|//' | sort -u
```

Then diff that inventory against the labels your aspect actually emitted (the `original_label`
fields in the produced JSON). Every node in `(inventory − emitted)` is something you *chose* to
skip — eyeball that set and confirm each is genuinely non-package (toolchain, scaffolding, build
tooling). If a real dependency is in there, widen `_PACKAGE_KINDS`, relax the coordinate check, or
add an explicit name/label allowlist for that node. The inventory makes "what got dropped" visible
instead of trusting the heuristics blindly.

### Per-ecosystem summary (from the diff)

| Ecosystem | Name/version on target? | Watch out for |
|-----------|-------------------------|---------------|
| java (maven) | Yes — `maven_coordinates` tag | toolchain/cc nodes → must kind-gate |
| javascript (npm) | Yes — `package`/`version` attrs | transitive deps via npm_package_store links → edge completeness |
| golang | name yes (`importpath`), version no | versions need `json_go_mod`; filter internal/generated nodes |

## When you can't classify

If the name or version for the target's rule class lives only in a **custom provider** (not in any
attribute and not derivable from the label), Starlark can't enumerate it generically — the printed
`ctx.rule.attr`/`ctx.attr` won't reveal it. Don't guess. Tell the user exactly which field you
couldn't source and ask them to point at the provider/field (or accept a label-derived name with
`ref` as version). A wrong purl silently corrupts the SBOM, which is worse than an explicit gap.
