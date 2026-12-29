# bazel-helper

Claude Code plugins that help Endor Labs customers scan Bazel workspaces with `endorctl`.

If your workspace has Bazel rules that `endorctl` doesn't support, such as in-house rules, use the
`aspect-generator` plugin to write a custom aspect for them.

## `aspect-generator`

A [Claude Code skill](https://code.claude.com/docs/en/skills) for building **Endor Labs custom Bazel
SCA aspects** — the `.bzl` aspect files endorctl needs to resolve dependencies for Bazel rule classes
it doesn't natively support.

When an `endorctl` Bazel scan can't produce an SBOM for a target because its rule class is
unsupported, this skill:

1. **Discovers** the rule class's attributes by running a `*`-traversing probe aspect on a single
   target (printing each node's kind, attributes, and a unique node inventory).
2. **Classifies** which attributes carry the package name / version / dependency edges.
3. **Authors** self-contained, independently-testable aspect files under
   `.endorctl/aspects/custom/{ecosystem}/{rule_class}/` that plug into endorctl. They load
   nothing from outside your workspace and **don't rely on `external_target_json`**.
4. **Verifies** the result (kind-noise / completeness / version checks, and an optional rigorous
   `PackageVersion` diff against a normal scan).

For JavaScript rules, the same aspect can also emit the files that endorctl needs for
**reachability** (call graphs). A dry run then checks that every file the target ships was emitted, and
fails hard if not. **Python reachability is work in progress** and not part of the skill yet. See
`skills/aspect-generator/references/reachability.md`.

## Install

You need [Claude Code](https://code.claude.com/docs), Python 3, `endorctl`, and a Bazel workspace that
builds. In Claude Code, run:

```
/plugin marketplace add https://github.com/endorlabs/bazel-helper.git
/plugin install aspect-generator@bazel-helper
```

Restart your Claude Code session; the `aspect-generator` skill appears in the available-skills list
and triggers when you ask to add aspect support for an unsupported Bazel rule class.

The plugin is pinned to release tags — installs and updates track tagged versions, never `main`. Run
`/plugin marketplace update` to pick up new releases.

## Use

Open Claude Code in your Bazel workspace and name one target that uses the unsupported rule:

> Add Endor aspect support for `//services/billing:billing`. I also want reachability.

The skill shows you the `bazel` commands and asks before it runs them. It writes the aspect to
`.endorctl/aspects/custom/`. Commit that folder, then scan with aspects turned on:

```
endorctl scan --use-bazel --use-bazel-aspects \
  --bazel-include-targets=//services/billing:billing
```

Name your targets with `--bazel-include-targets` or `--bazel-targets-query`. By default, endorctl looks for
`py_binary` and `java_binary` targets only.

For JavaScript reachability, use endorctl v1.7.1302 or later, add `--bazel-beta-features`, and don't use
`--quick-scan`.

## Layout

```
.claude-plugin/
├── marketplace.json         # marketplace catalog (name: bazel-helper)
└── plugin.json              # plugin manifest (name: aspect-generator)
skills/aspect-generator/
├── SKILL.md                 # workflow + the endorctl contract (start here)
├── references/
│   ├── endorctl-contract.md # hard requirements: filenames, exported symbol, params, output group
│   ├── reachability.md      # call graph inputs: who uses them, contract, dry run, failures
│   └── classification.md    # how to map attributes → name/version/edges, per-ecosystem caveats
├── assets/
│   ├── common/              # self-contained provider, utils and reachability .bzl (copied into the workspace)
│   ├── discovery/           # the `*`-traversing probe aspect
│   └── templates/           # rule.bzl / rule_test.bzl / BUILD.bazel templates
├── scripts/                 # inventory.sh, collect_bom.py, diff_pv.py, reachability_dry_run.sh
└── evals/                   # behavioral evals + description-triggering eval set
```

## Releasing (maintainers)

The plugin `source.ref` in `marketplace.json` points at a version tag, so cutting a release is:

1. Bump `version` in `.claude-plugin/plugin.json`.
2. Update `source.ref` in `.claude-plugin/marketplace.json` to the new tag.
3. Merge, then tag the release commit (`git tag vX.Y.Z && git push origin vX.Y.Z`).

## Notes

- The generated aspects are **self-contained** and **independently `bazel test`-able** — they load
  only from a small `common/` library the skill installs in the target workspace.
- Read `skills/aspect-generator/references/endorctl-contract.md` before modifying the templates; the
  filenames, the exported `endor_resolve_dependencies` symbol, the injected aspect parameters, and
  the `endor_sca_info` output group are load-bearing for endorctl integration.
```

## License

Copyright 2026 Endor Labs, Inc. Licensed under the [Apache License 2.0](LICENSE).
