<p align="center">
  <a href="https://github.com/kagome-sh/facet">
    <img src="https://raw.githubusercontent.com/kagome-sh/.github/e2850fd5da78a4eff0c089c946996d447ffb98e8/profile/assets/icon.png" width="160" alt="Kagome logo">
  </a>
</p>

<h1 align="center">homebrew-tap</h1>

<p align="center">Install Facet and kago with Homebrew.</p>

<p align="center">
  <a href="https://github.com/kagome-sh/homebrew-tap/actions/workflows/ci.yml"><img src="https://github.com/kagome-sh/homebrew-tap/actions/workflows/ci.yml/badge.svg?branch=master" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
</p>

<p align="center">
  <a href="#overview">Overview</a> ·
  <a href="#install">Install</a> ·
  <a href="#published-release-updates">Release updates</a> ·
  <a href="#formula-maintenance">Formula maintenance</a> ·
  <a href="#cask-maintenance">Cask maintenance</a> ·
  <a href="#contributing">Contributing</a> ·
  <a href="#license">License</a>
</p>

## Overview

This is the Kagome Homebrew tap for the [Facet CLI](https://github.com/kagome-sh/facet),
[Facet for macOS](https://github.com/kagome-sh/app), and
[kago](https://github.com/kagome-sh/kago). The tap publishes each package
after its first upstream stable release passes validation.

## Install

### Facet CLI

Facet applies configuration across coding agents and manages credentials and
quotas. The CLI requires macOS 15 (Sequoia) or later and Xcode 26.4 or later
(Swift 6.3). The macOS version must also support the installed Xcode release.

```sh
brew install kagome-sh/tap/facet
facet --version
```

Once the formula is published, use `brew install --HEAD kagome-sh/tap/facet`
to build the upstream `master` branch.

### kago

kago runs agents in isolated Linux micro-VMs.

```sh
brew install kagome-sh/tap/kago
kago --help
```

### Facet for macOS

```sh
brew install --cask kagome-sh/tap/facet
```

The qualified install grants [Homebrew trust](https://docs.brew.sh/Tap-Trust)
for this cask on Homebrew versions that require tap trust. The universal app
requires macOS 15 (Sequoia) or later and supports Apple silicon and Intel.
Open **Facet** from Applications after installation. Its bundle ID is
`sh.kagome.facet`.

## Published-release updates

[Update published releases](.github/workflows/update-releases.yml) runs hourly
and can be dispatched on `master` using a four-stage pull-based pipeline
(`discover → stage → verify → propose`):

1. `discover` (read-only `GITHUB_TOKEN`) queries `kagome-sh/facet`,
   `kagome-sh/kago` and `kagome-sh/app` for stable releases. A package with
   no published release produces no update.
2. `stage` (read-only) renders candidate `Formula/facet.rb`,
   `Formula/kago.rb` and `Casks/facet.rb` files into an artifact.
3. `verify` (read-only macOS runner) runs `brew style`, `brew audit --strict`,
   `brew install` and `brew test`, and checks the cask signature and bundle ID
   before the proposal job can mint a write token.
4. `propose` (default branch only, after `verify` succeeds) mints a short-lived
   token for the repository-scoped `kagome-tap-updater` App
   (`contents: write`, `pull_requests: write`), opens or updates the proposal
   PR, and enables auto-merge (`gh pr merge --auto --squash --subject ... --body ''`).

Run the updater tests from the tap root with
`python3 -B -m unittest discover -s tests`. To inspect upstream releases without
mutating anything, run
`python3 -B scripts/release_updates.py discover /tmp/kagome-tap-release-update.json`.

## Formula maintenance

Prepare formula updates after the upstream release is published. For Facet,
follow the [Facet release checklist](https://github.com/kagome-sh/facet/blob/master/Documentation/Reference/Release.md).
Select the release archive, verify its SHA-256 digest, and update the formula's
source URL, checksum, dependencies and test block as needed. Include the selected
release, digest and validation results in the pull request, as required by the
[family versioning standard](https://github.com/kagome-sh/.github/blob/master/VERSIONING.md).

Use a fresh macOS environment with Homebrew and an unregistered
`kagome-sh/tap` namespace. From a committed task worktree, run the
[shared Homebrew validation commands](https://github.com/kagome-sh/github-workflows#local-validation)
using a checkout of the shared workflow repository at the accepted CI revision:

```sh
bash /path/to/github-workflows/scripts/check-homebrew kagome-sh/tap
# Also source-install and test changed formulae:
bash /path/to/github-workflows/scripts/check-homebrew kagome-sh/tap origin/master HEAD
```

The shared script temporarily registers this checkout as the tap and removes
that registration on exit. It runs `brew style` and `brew audit --strict` for
every `Formula/*.rb`. With base and head revisions, it also runs
`brew install --build-from-source` and `brew test` for changed formulae that
still exist. Source installation modifies the local Homebrew installation.
With no formulae, validation succeeds with a notice.

On pull requests, CI uses the PR base and head to select changed formulae and
validates the checkout's test merge commit. Deleted formulae are not installed.
The required contexts are `policy / policy` and `homebrew / homebrew`, supplied
by the pinned reusable workflows in `kagome-sh/github-workflows`. Both
workflows run on branch pushes and pull requests. Title edits rerun only source
policy. Both workflows also support manual dispatch.

For workflow changes, run `actionlint` on every workflow.

## Cask maintenance

Update `Casks/facet.rb` after the
[upstream app release](https://github.com/kagome-sh/app/releases) is published.
Verify the SHA-256 digest of `Facet-<version>-universal.zip` from the
`v<version>` release. Update the cask version and checksum together. Include
the release, digest and validation results in the pull request.

The `cask` CI job checks Homebrew style, installs the published archive into
a temporary application directory and verifies the installed app's code
signature and bundle ID. Run the same checks from the tap root in a fresh
macOS environment with Homebrew and an unregistered `kagome-sh/tap` namespace.
Commit the candidate first so Homebrew can clone the checkout.

```sh
appdir="$(mktemp -d)"
brew style Casks/facet.rb
brew tap kagome-sh/tap "$PWD"
brew install --cask --appdir="$appdir" kagome-sh/tap/facet
codesign --verify --deep --strict "$appdir/Facet.app"
bundle_id="$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$appdir/Facet.app/Contents/Info.plist")"
test "$bundle_id" = sh.kagome.facet
brew uninstall --cask kagome-sh/tap/facet
brew untap kagome-sh/tap
rmdir "$appdir"
```

## Social preview

Render and check the committed
[social preview](.github/assets/social-preview/social-preview.png) locally with
the local `github-readme-design` toolchain.
Use the `kagome-sh/.github` standard's `DESIGN.md`, `.github/design/fonts`,
`profile/catalog.json` and light-page icon at `profile/assets/icon.png`, with
repository selector `homebrew-tap`. Follow the toolchain's documented render
and check commands, review the generated PNG and commit it.

## Contributing

Read the organization's
[contributing guide](https://github.com/kagome-sh/.github/blob/master/CONTRIBUTING.md)
and follow its
[maintenance change flow](https://github.com/kagome-sh/.github/blob/master/MAINTENANCE.md#change-flow).
See [Formula maintenance](#formula-maintenance) and
[Cask maintenance](#cask-maintenance) for the repository's validation commands.

## License

Available under the [MIT License](LICENSE).
