# bazel-helper

A private Claude Code plugin marketplace for Endor Labs Bazel tooling.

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
   `.endorctl/aspects/custom/{ecosystem}/{rule_class}/` that plug into endorctl — with **no monorepo
   dependency** and **without relying on `external_target_json`**.
4. **Verifies** the result (kind-noise / completeness / version checks, and an optional rigorous
   `PackageVersion` diff against a normal scan).

## Install

You need SSH access to this org-private repo (any monorepo dev already has it).

```
/plugin marketplace add git@github.com:endorlabs/bazel-helper.git
/plugin install aspect-generator@bazel-helper
```

Restart your Claude Code session; the `aspect-generator` skill appears in the available-skills list
and triggers when you ask to add aspect support for an unsupported Bazel rule class.

The plugin is pinned to release tags — installs and updates track tagged versions, never `main`. Run
`/plugin marketplace update` to pick up new releases.

## Layout

```
.claude-plugin/
├── marketplace.json         # marketplace catalog (name: bazel-helper)
└── plugin.json              # plugin manifest (name: aspect-generator)
skills/aspect-generator/
├── SKILL.md                 # workflow + the endorctl contract (start here)
├── references/
│   ├── endorctl-contract.md # hard requirements: filenames, exported symbol, params, output group
│   └── classification.md    # how to map attributes → name/version/edges, per-ecosystem caveats
├── assets/
│   ├── common/              # self-contained provider.bzl + utils.bzl (copied into the workspace)
│   ├── discovery/           # the `*`-traversing probe aspect
│   └── templates/           # rule.bzl / rule_test.bzl / BUILD.bazel templates
├── scripts/                 # inventory.sh, collect_bom.py, diff_pv.py (verification helpers)
└── evals/                   # behavioral evals + description-triggering eval set
```

## Releasing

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
