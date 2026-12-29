# The endorctl ↔ custom-aspect contract

## Contents

- [0. Enabling aspect scanning](#0-enabling-aspect-scanning)
- [1. Directory + filename](#1-directory--filename)
- [2. Exported symbol](#2-exported-symbol)
- [3. Aspect parameters endorctl injects](#3-aspect-parameters-endorctl-injects)
- [4. Output group and file name](#4-output-group-and-file-name)
- [5. The JSON shape](#5-the-json-shape)
- [6. The scanned target's own node](#6-the-scanned-targets-own-node)
- [7. Purl types](#7-purl-types)
- [Why no `@endor_monorepo//` / no `external_target_json`](#why-no-endor_monorepo--no-external_target_json)

endorctl auto-discovers custom aspects purely from the filesystem — there is no registration
step and no code change on endorctl's side. It scans the aspects root's `custom/` directory, treats
each `{ecosystem}/{rule_class}/` directory as support for that rule class, and invokes the aspect by
a path it *computes* from the rule class. Every requirement below exists because endorctl derives
something from a fixed convention.

## 0. Enabling aspect scanning

Aspect-based scanning is **opt-in**. The generated files are never read unless the scan runs with:

```
endorctl scan --use-bazel --use-bazel-aspects
```

(`--use-bazel-aspects` defaults to false; env `ENDOR_SCAN_USE_BAZEL_ASPECTS=true`.) A scan without
those flags ignores the aspects root entirely, which looks exactly like "the aspect did nothing".

The aspects root itself is `--bazel-aspect-package`, default `@//.endorctl/aspects`, and it is split
into `oss/` and `custom/`. If the user overrides it (e.g. `--bazel-aspect-package=@//aspects` ⇒
`@//aspects/custom`), then **every path in this document shifts** and the generated aspect's two
`load()` statements must point at the relocated `custom/common` package — endorctl still finds the
aspect by the label it computes from that root, so a stale load path fails at load time with
"Every .bzl file must have a corresponding package".

## 1. Directory + filename

```
{aspects_root}/custom/{ecosystem}/{rule_class}/{rule_class}.bzl
```

- `{rule_class}` (both the directory and the `.bzl` filename) must equal the Bazel rule class
  **exactly** — this match is **case-sensitive**. endorctl builds the aspect filename as
  `{rule_class} + ".bzl"`. A target's rule class is the `kind` printed by the discovery aspect (and
  shown by `bazel query --output=label_kind`).
- `{ecosystem}` is the **language directory**, matched **case-insensitively**, and must be one of:
  `golang` (or `go`), `java`, `scala`, `kotlin`, `python`, `rust`, `javascript`, `swift`.
  An unrecognised directory is **skipped silently** — the rule class is simply never registered and
  the scan later reports "not supported for aspect execution" with nothing pointing at the
  directory name as the cause.
- Exactly **two levels** under `custom/` are scanned. `custom/java/rules_java/java_binary/` is not
  found; it must be `custom/java/java_binary/`.
- The language directory determines only the **language/ecosystem enum** endorctl assigns to the
  target. It does **not** determine the purl type the aspect emits — see §7.

`custom/common/` (this skill's shared library) is not a language directory, so it is skipped by the
same rule that skips anything unrecognised — which is why installing it there is safe.

## 2. Exported symbol

The `.bzl` must define a top-level binding named exactly:

```python
endor_resolve_dependencies = aspect(...)
```

endorctl invokes `{...}/{rule_class}.bzl%endor_resolve_dependencies`. A different name (or only a
private `_impl`) means endorctl can't find the aspect.

## 3. Aspect parameters endorctl injects

On every aspect build endorctl passes **exactly** these:

```
--aspects_parameters=external_target_json=<json>
--aspects_parameters=ref=<git-ref>
--aspects_parameters=json_go_mod=<json>      # ONLY when the target's language resolves to Go
```

Bazel raises an error if an aspect receives a parameter it doesn't declare, so the aspect's `attrs`
**must declare** `ref` and `external_target_json`, plus `json_go_mod` when the ecosystem directory
maps to Go. `json_go_mod` is `{}` unless a Go vendor manifest was resolved.

`log_level` is **not** injected by endorctl. Declaring it is harmless and matches the shipped OSS
aspects, but it is optional — the "Bazel errors on undeclared injected params" rationale does not
apply to it.

The skill deliberately declares `external_target_json` and then never reads it: a custom aspect
resolves name/version/edges only from the target itself, which is what makes it runnable — and
testable — outside endorctl. `ref` is the right source for a first-party target's "version".

## 4. Output group and file name

The aspect must return, for each target it runs on:

```python
return [OutputGroupInfo(endor_sca_info = depset(
    direct = [output_file],
    transitive = child_depsets,
))]
```

- The group name is literally `endor_sca_info`.
- A second group, `endor_reachability_info`, is optional and only for JavaScript. See
  `reachability.md`.
- `output_file` is a JSON `json.encode(EndorDependencyInfo(...))`.
- **The file name must end in `_resolved_dependencies.json`.** With beta features enabled endorctl
  builds with `--remote_download_outputs=minimal` plus
  `--remote_download_regex=.*_resolved_dependencies\.json$`, so an output named anything else is
  never materialised locally and is skipped as a bytestream URI. The name must also be unique per
  target — derive it from the label.
- Children's depsets go in `transitive` so endorctl collecting the root's output group transitively
  pulls every node's JSON. Pass them **unflattened**: calling `.to_list()` at each node and
  rebuilding a flat depset is quadratic over the graph, and real targets reach thousands of nodes.
  endorctl reads these file paths from the Build Event Protocol.

## 5. The JSON shape

`EndorDependencyInfo` serializes to the fields endorctl's BEP reader expects. The schema is
**closed and parsed strictly**: endorctl uses `protojson.Unmarshal` into `aspects.v1.DependencyNode`
with no `DiscardUnknown`, so **adding any field aborts the whole scan** ("unable to parse dependency
file"). Only the six fields below exist. endorctl also parses **only the first line** of the file,
so it must contain exactly one JSON object.

| field            | meaning                                                                     |
|------------------|-----------------------------------------------------------------------------|
| `original_label` | canonical label, normalized to `@@//...`                                    |
| `purl`           | `pkg:{purl_type}/{name}@{version}` — see §7                                 |
| `dependencies`   | list of direct dependency labels (also normalized to `@@//...`)             |
| `internal`       | `true` for workspace/first-party, `false` for third-party                   |
| `vendored`       | `true` for vendored deps                                                    |
| `hide`           | `true` for a non-package node that sits on real edges — see below           |

**An empty `purl` does not mean "unknown but tracked".** A node whose purl yields an empty name is
**dropped outright** with the warning "Unable to parse name from purl". If a node has no coordinates
but must keep its edges, emit it with `purl = ""` **and `hide = true`**.

**`hide` expands, it does not omit.** endorctl removes the hidden node and rewires its importers to
its dependencies (`resolveSkippedDeps`); a hidden node with an empty purl additionally keeps its
full label instead of being collapsed to its repo. So the correct treatment of a reachable node that
isn't a package — a `rules_jvm_external` helper, a `//_groups:*_pkg` aggregator — is a hidden node
**with its edges**, not the absence of a node. Emitting nothing leaves the parent's edge dangling
and orphans every real package underneath it.

## 6. The scanned target's own node

endorctl searches the emitted nodes for the scanned target's label, trying both
`@@{target}` and the package-only form `@@{package}`, and **hard-fails the scan** when neither is
present:

```
target node not found with labels @@//path/to:target or @@//path/to
```

So the target's own rule class must stay in `_PACKAGE_KINDS`, and the coordinate check must never
gate the root out. A **hidden** root does NOT satisfy this search. `MergeDependencyGraph` drops
every node whose `hide` is true, and the surviving list is what the label search iterates, so a
hidden root fails with the same error as an absent one. The root must be emitted with
`hide = false`.

Two consequences for the generated aspect. The coordinate gate must hide only external nodes,
because a scanned target is always workspace-internal. The kind gate must not be the one thing
standing between the root and the scan, because a hand-filled `_PACKAGE_KINDS` that omits the
root's kind produces no root node at all.

## 7. Purl types

The purl type is chosen by the aspect and is **independent of the ecosystem directory name**. Only
these types are recognised:

| language directory      | purl type |
|-------------------------|-----------|
| `golang` / `go`         | `golang`  |
| `java` / `scala` / `kotlin` | `maven`   |
| `python`                | `pypi`    |
| `rust`                  | `cargo`   |
| `javascript`            | `npm`     |
| `swift`                 | `swift`   |

Emitting the directory name as the purl type (`pkg:java/…`, `pkg:python/…`) produces a type endorctl
does not know. For maven that is actively destructive: the maven branch parses the name as
`group:artifact`, and a non-maven type both mis-parses it as `group/artifact` and loses the guard
that keeps external Maven artifacts distinct — every artifact under a hub repo such as `@@maven`
collapses into a single graph node.

## Why no `@endor_monorepo//` / no `external_target_json`

The official OSS aspects live in the Endor monorepo and `load()` shared helpers from
`@endor_monorepo//...`; endorctl rewrites that prefix when it extracts them into a customer
workspace. Custom aspects authored in place get **no such rewrite**, so they cannot reference
`@endor_monorepo//`. This skill instead installs a tiny self-contained `common/` library in the
workspace and loads from `{aspects_root}/custom/common`.

The OSS Go aspect also depends on `external_target_json` — a side-channel JSON endorctl builds by
querying `//external:*` + `bazel mod show_repo` — because attributes of *external repository* rules
(`go_repository`, `http_archive`: importpath/version/urls/strip_prefix/commit/tag) aren't visible
to an aspect running over the configured target graph. A custom aspect that depended on that JSON
could not be run or tested standalone. So custom aspects derive everything from the target's own
attributes, its label, or providers — and when that genuinely isn't possible, the skill surfaces
the gap instead of silently falling back.
