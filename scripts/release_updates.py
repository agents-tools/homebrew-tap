#!/usr/bin/env python3
"""Reconcile the tap's stable formulae and cask with published GitHub releases.

Supports the four-stage release pipeline (discover -> stage -> verify -> propose):
- Handles 0 published upstream releases as a clean no-op.
- Parameterizes host/API endpoints via GITHUB_SERVER_URL / GITHUB_API_URL / GH_HOST.
- Enables auto-merge (--auto --squash --subject ... --body '') on the verified proposal PR.
"""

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
from urllib.parse import urlencode, urlsplit


BASE = "master"
BRANCH = "automation/published-release-updates"
FACET_FORMULA = "Formula/facet.rb"
KAGO_FORMULA = "Formula/kago.rb"
CASK = "Casks/facet.rb"
FORMULAE = {
    FACET_FORMULA: ("facet", "Configure coding agents and manage credentials and quotas"),
    KAGO_FORMULA: ("kago", "Run coding agents in isolated Linux micro-VMs"),
}
PACKAGES = (*FORMULAE, CASK)
TITLE = "chore: update published releases"
REQUIRED_CHECKS = {"policy / policy", "homebrew / homebrew", "cask"}
VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
SHA256 = r"[0-9a-f]{64}"


def server_url():
    return os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")


def tap_repo():
    return os.environ.get("TAP_REPOSITORY", "kagome-sh/homebrew-tap")


def org_name():
    return tap_repo().split("/", 1)[0]


def package_repo(path):
    name = "app" if path == CASK else FORMULAE[path][0]
    return f"{org_name()}/{name}"


def formula_url_prefix(path):
    return f"{server_url()}/{package_repo(path)}/archive/refs/tags/"


def cask_url_template():
    return (
        f"{server_url()}/{package_repo(CASK)}/releases/download/v#{{version}}/"
        "Facet-#{version}-universal.zip"
    )


def gh_env():
    env = dict(os.environ)
    host = urlsplit(server_url()).netloc
    if host and host != "github.com":
        env.setdefault("GH_HOST", host)
        if not env.get("GH_ENTERPRISE_TOKEN") and env.get("GH_TOKEN"):
            env["GH_ENTERPRISE_TOKEN"] = env["GH_TOKEN"]
    return env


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
        text=True, timeout=90, env=gh_env(),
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
    tag_name: str = ""

    def __post_init__(self):
        version_key(self.version)
        require(re.fullmatch(SHA256, self.digest), "Invalid release SHA-256")


def latest_release(repository, prefixes=("", "v")):
    releases = api(f"repos/{repository}/releases?per_page=100", paginate=True)
    stable = []
    for page in releases:
        for release in page:
            if release.get("draft") or release.get("prerelease"):
                continue
            tag = release.get("tag_name", "")
            for prefix in prefixes:
                if re.fullmatch(re.escape(prefix) + VERSION, tag):
                    stable.append((version_key(tag.removeprefix(prefix)), release))
                    break
    if not stable:
        return None
    return max(stable, key=lambda item: item[0])[1]


def formula_release(path):
    release = latest_release(package_repo(path))
    if release is None:
        return None
    tag = release["tag_name"]
    version = tag.removeprefix("v")
    digest = hashlib.sha256(download(f"{formula_url_prefix(path)}{tag}.tar.gz")).hexdigest()
    return Release(version, digest, tag_name=tag)


def app_release():
    release = latest_release(package_repo(CASK), ("v",))
    if release is None:
        return None
    tag = release["tag_name"]
    version = tag.removeprefix("v")
    filename = f"Facet-{version}-universal.zip"
    download_url = f"{server_url()}/{package_repo(CASK)}/releases/download/{tag}/{filename}"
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
    return Release(version, digest, tag_name=tag)


def formula_template(path, release):
    name, description = FORMULAE[path]
    tag = release.tag_name or release.version
    head = f'  head "{server_url()}/{package_repo(path)}.git", branch: "master"\n' if path == FACET_FORMULA else ""
    build_dependency = '  depends_on "openssl@3"\n' if path == KAGO_FORMULA else ""
    build_environment = '    ENV["OPENSSL_DIR"] = Formula["openssl@3"].opt_prefix\n' if path == KAGO_FORMULA else ""
    command = (
        '    assert_equal "facet #{version}", shell_output("#{bin}/facet --version").strip\n'
        if path == FACET_FORMULA
        else '    assert_match "USAGE: kago", shell_output("#{bin}/kago --help")\n'
    )
    return (
        f'class {name.capitalize()} < Formula\n'
        f'  desc "{description}"\n'
        f'  homepage "{server_url()}/{package_repo(path)}"\n'
        f'  url "{formula_url_prefix(path)}{tag}.tar.gz"\n'
        f'  sha256 "{release.digest}"\n'
        '  license "MIT"\n'
        f'{head}\n'
        '  depends_on xcode: ["26.4", :build]\n'
        '  depends_on macos: :sequoia\n'
        f'{build_dependency}\n'
        '  def install\n'
        f'{build_environment}'
        f'    system "swift", "build", "-c", "release", "--disable-sandbox", "--product", "{name}"\n'
        f'    bin.install ".build/release/{name}"\n'
        '  end\n\n'
        '  test do\n'
        f'{command}'
        '  end\n'
        'end\n'
    )


def cask_template(release):
    return (
        '# frozen_string_literal: true\n\n'
        'cask "facet" do\n'
        f'  version "{release.version}"\n'
        f'  sha256 "{release.digest}"\n\n'
        f'  url "{cask_url_template()}"\n'
        '  name "Facet"\n'
        '  desc "Manage agent skills and instructions"\n'
        f'  homepage "{server_url()}/{package_repo(CASK)}"\n\n'
        '  depends_on macos: :sequoia\n\n'
        '  app "Facet.app"\n'
        'end\n'
    )


def single_match(pattern, source, path):
    matches = list(re.finditer(pattern, source, re.MULTILINE))
    require(len(matches) == 1, f"Expected one matching declaration in {path}")
    return matches[0]


def render_package(path, source, release):
    if release is None:
        return source
    if source is None:
        return cask_template(release) if path == CASK else formula_template(path, release)
    if path in FORMULAE:
        tag = release.tag_name or release.version
        pin = single_match(rf'^  url "{re.escape(formula_url_prefix(path))}v?({VERSION})\.tar\.gz"$', source, path)
        replacement = f'  url "{formula_url_prefix(path)}{tag}.tar.gz"'
    else:
        single_match(rf'^  url "{re.escape(cask_url_template())}"$', source, path)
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
    result = {}
    for path in PACKAGES:
        rendered = render_package(path, files.get(path), releases.get(path))
        if rendered is not None:
            result[path] = rendered
    return result


def heads():
    owner, name = tap_repo().split("/", 1)
    repository = graphql(
        """
        query ($owner: String!, $name: String!, $base: String!, $branch: String!) {
          repository(owner: $owner, name: $name) {
            base: ref(qualifiedName: $base) { target { oid } }
            proposal: ref(qualifiedName: $branch) { target { oid } }
          }
        }
        """,
        owner=owner, name=name, base=f"refs/heads/{BASE}", branch=f"refs/heads/{BRANCH}",
    )["repository"]
    proposal = repository["proposal"]
    return repository["base"]["target"]["oid"], proposal["target"]["oid"] if proposal else None


def package_files(revision):
    files = {}
    for path in PACKAGES:
        try:
            metadata = api(f"repos/{tap_repo()}/contents/{path}?ref={revision}")
        except subprocess.CalledProcessError:
            files[path] = None
            continue
        require(metadata["type"] == "file" and metadata["encoding"] == "base64",
                f"Expected a regular package file at {path}")
        files[path] = base64.b64decode(metadata["content"]).decode()
    return files


def discover(plan_path):
    base, _ = heads()
    current = package_files(base)
    releases = {path: formula_release(path) for path in FORMULAE}
    releases[CASK] = app_release()
    desired = render(current, releases)
    changed = {k: v for k, v in current.items() if v is not None} != desired
    for path, release in releases.items():
        if release is None:
            print(f"{path}: no published stable release (no-op)")
        else:
            status = "update" if current.get(path) != desired.get(path) else "unchanged"
            print(f"{path}: {release.version} {release.digest} ({status})")
    if changed:
        plan_path.parent.mkdir(parents=True, exist_ok=True)
        plan_path.write_text(json.dumps({
            "base": base,
            "releases": {path: asdict(release) for path, release in releases.items() if release is not None},
        }))
    if output := os.environ.get("GITHUB_OUTPUT"):
        with Path(output).open("a") as stream:
            stream.write(f"changed={str(changed).lower()}\n")


def stage(plan_path, output_dir):
    plan = json.loads(plan_path.read_text())
    releases = {path: Release(**data) for path, data in plan["releases"].items()}
    current = package_files(plan["base"])
    desired = render(current, releases)
    for path, content in desired.items():
        if current.get(path) != content:
            dest = output_dir / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")


def require_checks():
    rules = api(f"repos/{tap_repo()}/rules/branches/{BASE}")
    required_checks = {
        check["context"]
        for rule in rules if rule["type"] == "required_status_checks"
        for check in rule["parameters"]["required_status_checks"]
    }
    missing = REQUIRED_CHECKS - required_checks
    require(not missing, f"Missing branch required checks: {', '.join(sorted(missing))}")


def signed_by_app(commit, bot):
    author = commit.get("author") or {}
    details = commit["commit"]
    return (
        author.get("login") == bot and author.get("type") == "Bot"
        and details["committer"]["email"] == "noreply@github.com"
        and details["message"] == TITLE
        and len(commit["parents"]) == 1
    )


def verify_existing_branch(base, head, bot):
    comparison = api(f"repos/{tap_repo()}/compare/{base}...{head}?per_page=100")
    commits = comparison["commits"]
    if (comparison["status"] == "behind" and comparison["merge_base_commit"]["sha"] == head
            and comparison["ahead_by"] == 0 and not commits):
        return False
    require(commits and len(commits) == comparison["ahead_by"]
            and all(signed_by_app(commit, bot) for commit in commits),
            f"Unexpected commit on {BRANCH}")
    require(all(file["filename"] in PACKAGES and file["status"] in ("added", "modified")
                for file in comparison["files"]), f"Unexpected files on {BRANCH}")
    return True


def current_pull(head, bot):
    query = urlencode({"head": f"{org_name()}:{BRANCH}", "state": "open"})
    pulls = api(f"repos/{tap_repo()}/pulls?{query}")
    require(len(pulls) <= 1, f"Multiple open pull requests for {BRANCH}")
    if not pulls:
        return None
    pull = pulls[0]
    require(pull["user"]["login"] == bot and pull["user"]["type"] == "Bot"
            and pull["head"]["sha"] == head and pull["head"]["ref"] == BRANCH
            and pull["head"]["repo"]["full_name"] == tap_repo()
            and pull["base"]["ref"] == BASE and pull["base"]["repo"]["full_name"] == tap_repo()
            and not pull["draft"], f"Unexpected open pull request for {BRANCH}")
    return pull


def create_commit(expected_head, edits, bot):
    commit = graphql(
        """
        mutation ($input: CreateCommitOnBranchInput!) {
          createCommitOnBranch(input: $input) { commit { oid } }
        }
        """,
        input={
            "branch": {"repositoryNameWithOwner": tap_repo(), "branchName": BRANCH},
            "expectedHeadOid": expected_head,
            "message": {"headline": TITLE},
            "fileChanges": {"additions": [
                {"path": path, "contents": base64.b64encode(contents.encode()).decode()}
                for path, contents in edits.items()
            ]},
        },
    )["createCommitOnBranch"]["commit"]["oid"]
    record = api(f"repos/{tap_repo()}/commits/{commit}")
    require(signed_by_app(record, bot) and record["parents"][0]["sha"] == expected_head,
            "GitHub did not verify the App's proposal commit and parent")
    return commit


def enable_auto_merge(number):
    subprocess.run(
        ["gh", "pr", "merge", str(number), "--repo", tap_repo(),
         "--auto", "--squash", "--subject", TITLE, "--body", ""],
        check=True, timeout=90, env=gh_env(),
    )
    print(f"Enabled auto-merge on {tap_repo()}#{number}")


def propose(plan_path, bot):
    plan = json.loads(plan_path.read_text())
    releases = {path: Release(**data) for path, data in plan["releases"].items()}
    base, head = heads()
    require(base == plan["base"], "The default branch advanced during discovery. Retry the workflow.")
    current = package_files(base)
    desired = render(current, releases)
    require({k: v for k, v in current.items() if v is not None} != desired,
            "The prepared plan contains no package changes")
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
            api(f"repos/{tap_repo()}/git/refs/heads/{BRANCH}", method="PATCH",
                payload={"sha": base, "force": False})
            head = base
    edits = {path: source for path, source in desired.items() if proposed.get(path) != source}
    if edits:
        require(heads() == (base, head), changed_ref)
        if not head:
            api(f"repos/{tap_repo()}/git/refs", method="POST",
                payload={"ref": f"refs/heads/{BRANCH}", "sha": base})
        head = create_commit(head or base, edits, bot)

    require(heads() == (base, head), "A proposal ref changed before creating or updating the pull request.")
    pull = current_pull(head, bot)
    body = "Verified published package updates. GitHub requires the tap checks before merging.\n\n"
    for path in PACKAGES:
        if path in releases and current.get(path) != desired.get(path):
            repository = package_repo(path)
            release = releases[path]
            tag = release.tag_name or release.version
            body += (f"- [`{repository}` {tag}]({server_url()}/{repository}/releases/tag/{tag}) "
                     f"with SHA-256 `{release.digest}`\n")
    if not pull:
        api(f"repos/{tap_repo()}/pulls", method="POST",
            payload={"title": TITLE, "body": body, "head": BRANCH, "base": BASE})
        pull = current_pull(head, bot)
        require(pull, "The App's new pull request could not be verified")
    elif pull["body"] != body or pull["title"] != TITLE:
        api(f"repos/{tap_repo()}/pulls/{pull['number']}", method="PATCH", payload={"title": TITLE, "body": body})
        pull = current_pull(head, bot)
        require(pull, "The App's updated pull request could not be verified")

    if not pull.get("auto_merge"):
        enable_auto_merge(pull["number"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="mode", required=True)
    p_discover = subparsers.add_parser("discover")
    p_discover.add_argument("plan", type=Path)
    p_stage = subparsers.add_parser("stage")
    p_stage.add_argument("plan", type=Path)
    p_stage.add_argument("output_dir", type=Path)
    p_propose = subparsers.add_parser("propose")
    p_propose.add_argument("plan", type=Path)
    options = parser.parse_args()
    if options.mode == "discover":
        discover(options.plan)
    elif options.mode == "stage":
        stage(options.plan, options.output_dir)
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
