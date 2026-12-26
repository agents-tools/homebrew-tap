---
description: Tie Kagome package updates to published releases and validate formulae, workflows and previews.
---
# Repository instructions

Read [README.md](README.md), especially Formula maintenance, before changing
formulae or workflows. Follow the organization's
[maintenance change flow](https://github.com/kagome-sh/.github/blob/master/MAINTENANCE.md#change-flow)
and inherited [contributing guide](https://github.com/kagome-sh/.github/blob/master/CONTRIBUTING.md).

- Keep formula sources and checksums tied to the published release selected by
  the [Facet release checklist](https://github.com/kagome-sh/facet/blob/master/Documentation/Reference/Release.md).
  Each upstream repository owns its implementation and release preparation.
- Run the README's formula validation for formula changes, including source
  installation and tests for changed formulae. An empty `Formula/` inventory
  must succeed with a notice.
- For workflow edits, read the shared
  [workflow guide](https://github.com/kagome-sh/github-workflows#calling-homebrew-validation),
  run `actionlint` on every workflow, and retain the required contexts
  `policy / policy` and `homebrew / homebrew`. Confirm those exact contexts on
  the candidate's real CI runs before required-check activation.
- Render and check the committed social preview locally with the
  local `github-readme-design` toolchain
  and the `kagome-sh/.github` standard inputs. Follow the README's local
  validation instructions and commit reviewed assets.
