#!/usr/bin/env python3
"""Reconcile the tap's stable CLI and app packages with published GitHub releases."""

import argparse
import base64
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlencode


TAP = "agents-tools/homebrew-tap"
BASE = "master"
BRANCH = "automation/published-release-updates"
CLI = "agents-tools/cli"
APP = "agents-tools/app"
FORMULA = "Formula/agents.rb"
CASK = "Casks/agents-app.rb"
TITLE = "chore: update published releases"
REQUIRED_CHECKS = {"policy / policy", "homebrew / homebrew", "cask"}
VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
SHA256 = r"[0-9a-f]{64}"
CLI_URL = f"https://github.com/{CLI}/archive/refs/tags/"
CASK_URL = (
    f"https://github.com/{APP}/releases/download/v#{{version}}/"
    "Agents-App-#{version}-universal.zip"
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def api(endpoint, *, method="GET", payload=None, paginate=False):
    command = ["gh", "api", "--method", method, endpoint]
    if paginate:
        command.extend(["--paginate", "--slurp"])
    if payload is not None:
        command.extend(["--input", "-"])
    output = subprocess.check_output(
        command, input=json.dumps(payload) if payload is not None else "",
        text=True, timeout=90,
    )
    return json.loads(output)


def graphql(query, **variables):
    return api("graphql", method="POST", payload={"query": query, "variables": variables})["data"]


def download(url):
    return subprocess.check_output(
        ["curl", "--fail", "--silent", "--show-error", "--location",
         "--proto", "=https", "--proto-redir", "=https", "--retry", "2", "--max-time", "60", "--", url],
        timeout=190,
    )


def version_key(version):
    require(re.fullmatch(VERSION, version), f"Invalid stable version {version!r}")
    return tuple(map(int, version.split(".")))


@dataclass(frozen=True)
class Release:
    version: str
    digest: str

    def __post_init__(self):
        version_key(self.version)
        require(re.fullmatch(SHA256, self.digest), "Invalid release SHA-256")


def latest_release(repository, prefix):
    releases = api(f"repos/{repository}/releases?per_page=100", paginate=True)
    stable = [
        release for page in releases for release in page
        if not release["draft"] and not release["prerelease"]
        and re.fullmatch(prefix + VERSION, release["tag_name"])
    ]
    require(stable, f"No published stable release for {repository}")
    return max(stable, key=lambda release: version_key(release["tag_name"].removeprefix(prefix)))


def cli_release():
    version = latest_release(CLI, "")["tag_name"]
    return Release(version, hashlib.sha256(download(f"{CLI_URL}{version}.tar.gz")).hexdigest())


def app_release():
    release = latest_release(APP, "v")
    version = release["tag_name"].removeprefix("v")
    filename = f"Agents-App-{version}-universal.zip"
    download_url = f"https://github.com/{APP}/releases/download/v{version}/{filename}"
    assets = {}
    for name, url in ((filename, download_url), (filename + ".sha256", download_url + ".sha256")):
        matches = [asset for asset in release["assets"] if asset["name"] == name]
        require(len(matches) == 1 and matches[0]["state"] == "uploaded"
                and matches[0]["browser_download_url"] == url, f"Missing published asset {name}")
        assets[name] = matches[0]
    checksum = re.fullmatch(
        rb'([0-9a-fA-F]{64})[ \t]+\*?' + re.escape(filename.encode()) + rb'\r?\n?',
        download(download_url + ".sha256"),
    )
    require(checksum, f"Invalid published checksum for {filename}")
    digest = checksum[1].decode().lower()
    require(assets[filename]["digest"] == f"sha256:{digest}",
            f"Published SHA-256 values disagree for {filename}")
    return Release(version, digest)


def single_match(pattern, source, path):
    matches = list(re.finditer(pattern, source, re.MULTILINE))
    require(len(matches) == 1, f"Expected one matching declaration in {path}")
    return matches[0]


def render_package(path, source, release):
    if path == FORMULA:
        pin = single_match(rf'^  url "{re.escape(CLI_URL)}({VERSION})\.tar\.gz"$', source, path)
        replacement = f'  url "{CLI_URL}{release.version}.tar.gz"'
    else:
        single_match(rf'^  url "{re.escape(CASK_URL)}"$', source, path)
        pin = single_match(rf'^  version "({VERSION})"$', source, path)
        replacement = f'  version "{release.version}"'
    checksum = single_match(rf'^  sha256 "({SHA256})"$', source, path)
    require(version_key(release.version) >= version_key(pin[1]),
            f"Published {path} version {release.version} is older than pinned {pin[1]}")
    if release.version == pin[1]:
        require(release.digest == checksum[1], f"Published digest changed for {path} at {pin[1]}")
        return source
    return source.replace(pin[0], replacement, 1).replace(checksum[0], f'  sha256 "{release.digest}"', 1)


def render(files, releases):
    return {path: render_package(path, files[path], releases[path]) for path in (FORMULA, CASK)}


def heads():
    repository = graphql(
        f"""
        query {{
          repository(owner: "agents-tools", name: "homebrew-tap") {{
            base: ref(qualifiedName: "refs/heads/{BASE}") {{ target {{ oid }} }}
            proposal: ref(qualifiedName: "refs/heads/{BRANCH}") {{ target {{ oid }} }}
          }}
        }}
        """
    )["repository"]
    proposal = repository["proposal"]
    return repository["base"]["target"]["oid"], proposal["target"]["oid"] if proposal else None


def package_files(revision):
    files = {}
    for path in (FORMULA, CASK):
        metadata = api(f"repos/{TAP}/contents/{path}?ref={revision}")
        require(metadata["type"] == "file" and metadata["encoding"] == "base64",
                f"Expected a regular package file at {path}")
        files[path] = base64.b64decode(metadata["content"]).decode()
    return files


def prepare(plan_path):
    base, _ = heads()
    current = package_files(base)
    releases = {FORMULA: cli_release(), CASK: app_release()}
    desired = render(current, releases)
    changed = current != desired
    for path, release in releases.items():
        status = "update" if current[path] != desired[path] else "unchanged"
        print(f"{path}: {release.version} {release.digest} ({status})")
    if changed:
        plan_path.write_text(json.dumps({
            "base": base, "releases": {path: asdict(release) for path, release in releases.items()},
        }))
    if output := os.environ.get("GITHUB_OUTPUT"):
        with Path(output).open("a") as stream:
            stream.write(f"changed={str(changed).lower()}\n")


def require_checks():
    rules = api(f"repos/{TAP}/rules/branches/{BASE}")
    required_checks = {
        check["context"]
        for rule in rules if rule["type"] == "required_status_checks"
        for check in rule["parameters"]["required_status_checks"]
        if check.get("integration_id") == 15368
    }
    missing = REQUIRED_CHECKS - required_checks
    require(not missing, f"Missing GitHub Actions branch requirements: {', '.join(sorted(missing))}")


def signed_by_app(commit, bot):
    author = commit.get("author") or {}
    details = commit["commit"]
    return (
        author.get("login") == bot and author.get("type") == "Bot"
        and details["verification"]["verified"] is True
        and details["committer"]["email"] == "noreply@github.com"
        and details["message"] == TITLE
        and len(commit["parents"]) == 1
    )


def verify_existing_branch(base, head, bot):
    comparison = api(f"repos/{TAP}/compare/{base}...{head}?per_page=100")
    commits = comparison["commits"]
    if (comparison["status"] == "behind" and comparison["merge_base_commit"]["sha"] == head
            and comparison["ahead_by"] == 0 and not commits):
        return False
    require(commits and len(commits) == comparison["ahead_by"]
            and all(signed_by_app(commit, bot) for commit in commits),
            f"Unexpected commit on {BRANCH}")
    require(all(file["filename"] in (FORMULA, CASK) and file["status"] == "modified"
                for file in comparison["files"]), f"Unexpected files on {BRANCH}")
    return True


def current_pull(head, bot):
    query = urlencode({"head": f"agents-tools:{BRANCH}", "state": "open"})
    pulls = api(f"repos/{TAP}/pulls?{query}")
    require(len(pulls) <= 1, f"Multiple open pull requests for {BRANCH}")
    if not pulls:
        return None
    pull = pulls[0]
    require(pull["user"]["login"] == bot and pull["user"]["type"] == "Bot"
            and pull["head"]["sha"] == head and pull["head"]["ref"] == BRANCH
            and pull["head"]["repo"]["full_name"] == TAP
            and pull["base"]["ref"] == BASE and pull["base"]["repo"]["full_name"] == TAP
            and not pull["draft"], f"Unexpected open pull request for {BRANCH}")
    require(not pull["auto_merge"], "The proposal has a persistent auto-merge request")
    return pull


def create_commit(expected_head, edits, bot):
    commit = graphql(
        """
        mutation ($input: CreateCommitOnBranchInput!) {
          createCommitOnBranch(input: $input) { commit { oid } }
        }
        """,
        input={
            "branch": {"repositoryNameWithOwner": TAP, "branchName": BRANCH},
            "expectedHeadOid": expected_head,
            "message": {"headline": TITLE},
            "fileChanges": {"additions": [
                {"path": path, "contents": base64.b64encode(contents.encode()).decode()}
                for path, contents in edits.items()
            ]},
        },
    )["createCommitOnBranch"]["commit"]["oid"]
    record = api(f"repos/{TAP}/commits/{commit}")
    require(signed_by_app(record, bot) and record["parents"][0]["sha"] == expected_head,
            "GitHub did not verify the App's proposal commit and parent")
    return commit


def pull_merge_state(number, base, head, bot):
    pull = graphql(
        """
        query ($number: Int!) {
          repository(owner: "agents-tools", name: "homebrew-tap") {
            pullRequest(number: $number) {
              state
              isDraft
              author { login __typename }
              baseRef { name target { oid } }
              headRef { name target { oid } }
              headRepository { nameWithOwner }
              autoMergeRequest { enabledAt }
              mergeStateStatus
            }
          }
        }
        """,
        number=number,
    )["repository"]["pullRequest"]
    # GraphQL Bot logins omit the [bot] suffix used by REST.
    author = {"login": bot.removesuffix("[bot]"), "__typename": "Bot"}
    require(pull and pull["state"] == "OPEN" and not pull["isDraft"]
            and pull["author"] == author
            and pull["baseRef"] == {"name": BASE, "target": {"oid": base}}
            and pull["headRef"] == {"name": BRANCH, "target": {"oid": head}}
            and pull["headRepository"] == {"nameWithOwner": TAP}
            and not pull["autoMergeRequest"],
            f"Proposal #{number} or its refs changed. Retry the workflow.")
    return pull["mergeStateStatus"]


def merge_if_ready(number, base, head, desired, bot):
    state = pull_merge_state(number, base, head, bot)
    if state != "CLEAN":
        print(f"{TAP}#{number} at {head} is {state}. The next workflow run will recheck it.")
        return
    require_checks()
    require(verify_existing_branch(base, head, bot) and package_files(head) == desired,
            f"Proposal #{number} does not match the verified package updates")
    require(pull_merge_state(number, base, head, bot) == "CLEAN",
            f"Proposal #{number} is no longer ready to merge. Retry the workflow.")
    subprocess.run(["gh", "pr", "merge", str(number), "--repo", TAP, "--squash",
                    "--match-head-commit", head, "--subject", TITLE, "--body", ""],
                   check=True, timeout=90)
    print(f"Squash-merged {TAP}#{number} at {head}")


def propose(plan_path, bot):
    plan = json.loads(plan_path.read_text())
    releases = {path: Release(**plan["releases"][path]) for path in (FORMULA, CASK)}
    base, head = heads()
    require(base == plan["base"], "The default branch advanced during discovery. Retry the workflow.")
    current = package_files(base)
    desired = render(current, releases)
    require(current != desired, "The prepared plan contains no package changes")
    require_checks()
    pull = current_pull(head, bot)

    proposed = current
    changed_ref = "A proposal ref changed during preparation. Retry the workflow."
    if head and head != base:
        if verify_existing_branch(base, head, bot):
            proposed = package_files(head)
            require(render(proposed, releases) == desired,
                    "The proposal branch contains packaging changes outside the release pins")
        else:
            require(not pull, "An open proposal points to a previous default-branch commit")
            require(heads() == (base, head), changed_ref)
            api(f"repos/{TAP}/git/refs/heads/{BRANCH}", method="PATCH",
                payload={"sha": base, "force": False})
            head = base
    edits = {path: source for path, source in desired.items() if proposed[path] != source}
    if edits:
        require(heads() == (base, head), changed_ref)
        if not head:
            api(f"repos/{TAP}/git/refs", method="POST",
                payload={"ref": f"refs/heads/{BRANCH}", "sha": base})
        head = create_commit(head or base, edits, bot)

    require(heads() == (base, head), "A proposal ref changed before creating or updating the pull request.")
    pull = current_pull(head, bot)
    body = "Verified published package updates. GitHub requires the tap checks before merging.\n\n"
    for path, repository, prefix in ((FORMULA, CLI, ""), (CASK, APP, "v")):
        if current[path] != desired[path]:
            release = releases[path]
            tag = prefix + release.version
            body += (f"- [`{repository}` {tag}](https://github.com/{repository}/releases/tag/{tag}) "
                     f"with SHA-256 `{release.digest}`\n")
    if not pull:
        api(f"repos/{TAP}/pulls", method="POST",
            payload={"title": TITLE, "body": body, "head": BRANCH, "base": BASE})
        pull = current_pull(head, bot)
        require(pull, "The App's new pull request could not be verified")
    elif pull["body"] != body or pull["title"] != TITLE:
        api(f"repos/{TAP}/pulls/{pull['number']}", method="PATCH", payload={"title": TITLE, "body": body})
        pull = current_pull(head, bot)
        require(pull, "The App's updated pull request could not be verified")

    merge_if_ready(pull["number"], base, head, desired, bot)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "propose"))
    parser.add_argument("plan", type=Path)
    options = parser.parse_args()
    if options.mode == "prepare":
        prepare(options.plan)
    else:
        slug = os.environ.get("APP_SLUG", "")
        require(re.fullmatch(r"[a-z0-9-]+", slug), "Missing GitHub App slug")
        propose(options.plan, f"{slug}[bot]")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Release update failed: {error}", file=sys.stderr)
        sys.exit(1)
