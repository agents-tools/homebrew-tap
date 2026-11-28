<p align="center">
  <a href="https://github.com/agents-tools/cli">
    <img src="https://raw.githubusercontent.com/agents-tools/.github/12f1ad84bd9536d6311f7c3e2c92feef54e34a9e/profile/assets/icon.png" width="160" alt="agents logo">
  </a>
</p>

<h1 align="center">homebrew-tap</h1>

<p align="center">Install agents with Homebrew.</p>

<p align="center">
  <a href="https://github.com/agents-tools/homebrew-tap/actions/workflows/ci.yml"><img src="https://github.com/agents-tools/homebrew-tap/actions/workflows/ci.yml/badge.svg?branch=master" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
</p>

<p align="center">
  <a href="#overview">Overview</a> ·
  <a href="#quick-look">Quick look</a> ·
  <a href="#install">Install</a> ·
  <a href="#published-release-updates">Release updates</a> ·
  <a href="#formula-maintenance">Formula maintenance</a> ·
  <a href="#cask-maintenance">Cask maintenance</a> ·
  <a href="#contributing">Contributing</a> ·
  <a href="#license">License</a>
</p>

## Overview

This is the Homebrew tap for [agents](https://github.com/agents-tools/cli),
the CLI for installing and updating agent skills and instructions, and
[Agents App](https://github.com/agents-tools/app), the native macOS app. The
formula and cask track their upstream releases. The tap has no independent
version or release tags.

## Quick look

```sh
brew tap agents-tools/tap
brew install agents-tools/tap/agents
agents --version
```

## Install

### Agents App

```sh
brew install --cask agents-tools/tap/agents-app
```

The fully qualified install grants [Homebrew trust](https://docs.brew.sh/Tap-Trust)
to the Agents App cask on Homebrew versions that require tap trust.

Agents App requires macOS 15 (Sequoia) or later. The cask installs the universal
app for Apple silicon and Intel. Open **Agents App** from Applications after
installation.

### agents CLI

The Quick look installs the stable release selected by
[Formula/agents.rb](Formula/agents.rb)'s archive URL and SHA-256. Homebrew,
macOS 15 (Sequoia) or later, and Xcode 26.4 or later (Swift 6.3) are required.
Building from source also requires a macOS version supported by that Xcode release.

For a development build from the upstream `master` branch, use the HEAD
channel:

```sh
brew install --HEAD agents-tools/tap/agents
```

Both channels build the public [source repository](https://github.com/agents-tools/cli).

## Published-release updates

[Update published releases](.github/workflows/update-releases.yml) runs hourly
and can be dispatched on `master`. It selects the highest published stable
version of each package. For the CLI, it hashes the source tarball for the
unprefixed release tag. For Agents App, it checks the published universal ZIP's
GitHub asset digest against its companion checksum at the `v`-prefixed release
tag. The workflow rejects downgrades and checksum changes to pinned versions.

Install the tap's dedicated GitHub App on this repository with **Contents**
and **Pull requests** write access. Configure the repository's
`AUTOMATION_APP_CLIENT_ID` variable and `AUTOMATION_APP_PRIVATE_KEY` secret
before the first package update. A release change uses these credentials to
create a short-lived token. The App prepares one pull request from
`automation/published-release-updates` using GitHub-verified commits. The
workflow requires the `policy / policy`, `homebrew / homebrew`, and `cask` branch
checks. Each run checks whether the PR is ready. If CI is still pending or a
check has failed, the PR stays open. The next scheduled run or a manual
dispatch checks it again and squash-merges only the verified proposal commit
once GitHub reports the PR ready.

The workflow recovers a branch created before an interrupted proposal by
fast-forwarding it to `master` when it is an ancestor of `master` and has no
open PR. If a check fails, inspect the proposal's CI run before retrying.

Run the updater tests from the tap root with
`python3 -B -m unittest discover -s tests`. To check the current releases
without creating a proposal, authenticate GitHub CLI and run
`python3 -B scripts/release_updates.py prepare /tmp/agents-tap-release-update.json`.
The command prints the current comparison and writes a plan only when a package
has an update.

## Formula maintenance

Prepare formula updates after the upstream release is published, following the
[agents release checklist](https://github.com/agents-tools/cli/blob/master/Documentation/Reference/Release.md).
Select the release archive, verify its SHA-256 digest, and update the formula's
source URL, checksum, dependencies and test block as needed. Include the selected
release, digest and validation results in the pull request, as required by the
[family versioning standard](https://github.com/agents-tools/.github/blob/master/VERSIONING.md).

Use a fresh macOS environment with Homebrew and an unregistered
`agents-tools/tap` namespace. From a committed task worktree, run the
[shared Homebrew validation commands](https://github.com/agents-tools/github-workflows#local-validation)
using a checkout of the shared workflow repository at the accepted CI revision:

```sh
bash /path/to/github-workflows/scripts/check-homebrew agents-tools/tap
# Also source-install and test changed formulae:
bash /path/to/github-workflows/scripts/check-homebrew agents-tools/tap origin/master HEAD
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
by the pinned reusable workflows in `agents-tools/github-workflows`. Both
workflows run on branch pushes and pull requests. Title edits rerun only source
policy. Both workflows also support manual dispatch.

For workflow changes, run `actionlint` on every workflow.

## Cask maintenance

Update [Casks/agents-app.rb](Casks/agents-app.rb) after the
[upstream app release](https://github.com/agents-tools/app/releases) is published.
Verify the universal ZIP's SHA-256 digest and update the cask version and
checksum together. Include the release, digest and validation results in the
pull request.

The `cask` CI job checks Homebrew style, installs the published archive into
a temporary application directory and verifies the installed app's code
signature. Run the same checks from the tap root in a fresh macOS environment
with Homebrew and an unregistered `agents-tools/tap` namespace. Commit the
candidate first so Homebrew can clone the checkout.

```sh
appdir="$(mktemp -d)"
brew style Casks/agents-app.rb
brew tap agents-tools/tap "$PWD"
brew install --cask --appdir="$appdir" agents-tools/tap/agents-app
codesign --verify --deep --strict "$appdir/Agents App.app"
brew uninstall --cask agents-tools/tap/agents-app
brew untap agents-tools/tap
rmdir "$appdir"
```

## Social preview

Render and check the committed
[social preview](.github/assets/social-preview/social-preview.png) locally with
the [github-readme-design toolchain](https://github.com/showxu/skills/blob/master/skills/github-readme-design/references/renderers.md).
Use the `agents-tools/.github` standard's `DESIGN.md`, `.github/design/fonts`,
`profile/catalog.json` and light-page icon at `profile/assets/icon.png`, with
repository selector `homebrew-tap`. Follow the toolchain's documented render
and check commands, review the generated PNG and commit it.

## Contributing

Read the organization's
[contributing guide](https://github.com/agents-tools/.github/blob/master/CONTRIBUTING.md)
and follow its
[maintenance change flow](https://github.com/agents-tools/.github/blob/master/MAINTENANCE.md#change-flow).
See [Formula maintenance](#formula-maintenance) and
[Cask maintenance](#cask-maintenance) for the repository's validation commands.

## License

Available under the [MIT License](LICENSE).
