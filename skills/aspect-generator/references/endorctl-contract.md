# The endorctl ↔ custom-aspect contract

endorctl auto-discovers custom aspects purely from the filesystem — there is no registration
step and no code change on endorctl's side. It scans `.endorctl/aspects/custom/`, treats each
`{ecosystem}/{rule_class}/` directory as support for that rule class, and invokes the aspect by a
path it *computes* from the rule class. Every requirement below exists because endorctl derives
something from a fixed convention.

## 1. Directory + filename

```
.endorctl/aspects/custom/{ecosystem}/{rule_class}/{rule_class}.bzl
```

- `{rule_class}` (both the directory and the `.bzl` filename) must equal the Bazel rule class
  **exactly**. endorctl builds the aspect filename as `{rule_class} + ".bzl"`. A target's rule
  class is the `kind` printed by the discovery aspect (and shown by `bazel query --output=label_kind`).
- `{ecosystem}` ∈ `{golang, java, python, scala, rust, javascript, swift}`. endorctl maps the
  directory name to a language and a purl type. (`golang`→go, `java`/`scala`→maven, `python`→pypi,
  `rust`→cargo, `javascript`→npm, `swift`→swift.)

## 2. Exported symbol

The `.bzl` must define a top-level binding named exactly:

```python
endor_resolve_dependencies = aspect(...)
```

endorctl invokes `{...}/{rule_class}.bzl%endor_resolve_dependencies`. A different name (or only a
private `_impl`) means endorctl can't find the aspect.

## 3. Aspect parameters endorctl injects

On every aspect build endorctl passes:

```
--aspects_parameters=external_target_json=<json>
--aspects_parameters=ref=<git-ref>
--aspects_parameters=json_go_mod=<json>      # ONLY when ecosystem == golang
```

Bazel raises an error if an aspect receives a parameter it doesn't declare, so the aspect's
`attrs` **must declare** `ref`, `log_level`, and `external_target_json` (plus `json_go_mod` for
golang). The skill deliberately declares `external_target_json` and then never reads it: a custom
aspect resolves name/version/edges only from the target itself, which is what makes it runnable —
and testable — outside endorctl. `ref` is the right source for a first-party target's "version".

## 4. Output group

The aspect must return, for each target it runs on:

```python
return [OutputGroupInfo(endor_sca_info = depset([output_file] + transitive_files))]
```

- The group name is literally `endor_sca_info`.
- `output_file` is a JSON `json.encode(EndorDependencyInfo(...))`.
- `transitive_files` are the `endor_sca_info` files of children, so endorctl collecting the root's
  output group transitively pulls every node's JSON. endorctl reads these file paths from the
  Build Event Protocol.

## 5. The JSON shape

`EndorDependencyInfo` serializes to the fields endorctl's BEP reader expects:

| field            | meaning                                                            |
|------------------|--------------------------------------------------------------------|
| `original_label` | canonical label, normalized to `@@//...`                           |
| `purl`           | `pkg:{ecosystem}/{name}@{version}` (empty string ⇒ unknown)        |
| `dependencies`   | list of direct dependency labels (also normalized to `@@//...`)    |
| `internal`       | `true` for workspace/first-party, `false` for third-party          |
| `vendored`       | `true` for vendored deps                                           |
| `hide`           | `true` to omit the node from the graph                             |

## Why no `@endor_monorepo//` / no `external_target_json`

The official OSS aspects live in the Endor monorepo and `load()` shared helpers from
`@endor_monorepo//...`; endorctl rewrites that prefix when it extracts them into a customer
workspace. Custom aspects authored in place get **no such rewrite**, so they cannot reference
`@endor_monorepo//`. This skill instead installs a tiny self-contained `common/` library in the
workspace and loads from `@//.endorctl/aspects/custom/common`.

The OSS Go aspect also depends on `external_target_json` — a side-channel JSON endorctl builds by
querying `//external:*` + `bazel mod show_repo` — because attributes of *external repository* rules
(`go_repository`, `http_archive`: importpath/version/urls/strip_prefix/commit/tag) aren't visible
to an aspect running over the configured target graph. A custom aspect that depended on that JSON
could not be run or tested standalone. So custom aspects derive everything from the target's own
attributes, its label, or providers — and when that genuinely isn't possible, the skill surfaces
the gap instead of silently falling back.
