# bazel-sca-builder

A [Claude Code skill](https://docs.claude.com/en/docs/claude-code/skills) for building **Endor Labs
custom Bazel SCA aspects** — the `.bzl` aspect files endorctl needs to resolve dependencies for
Bazel rule classes it doesn't natively support.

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

The skill lives at [`skills/bazel-custom-aspect/`](skills/bazel-custom-aspect/).

**User-level** (available in every project):

```bash
git clone git@github.com:endorlabs/bazel-sca-builder.git
cp -R bazel-sca-builder/skills/bazel-custom-aspect ~/.claude/skills/
```

**Project-level** (committed alongside a specific repo):

```bash
cp -R bazel-sca-builder/skills/bazel-custom-aspect <your-repo>/.claude/skills/
```

Restart your Claude Code session; the skill appears in the available-skills list and triggers when
you ask to add aspect support for an unsupported Bazel rule class.

## Layout

```
skills/bazel-custom-aspect/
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

## Notes

- The generated aspects are **self-contained** and **independently `bazel test`-able** — they load
  only from a small `common/` library this skill installs in the target workspace.
- Read `skills/bazel-custom-aspect/references/endorctl-contract.md` before modifying the templates;
  the filenames, the exported `endor_resolve_dependencies` symbol, the injected aspect parameters,
  and the `endor_sca_info` output group are load-bearing for endorctl integration.
