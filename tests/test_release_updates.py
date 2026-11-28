import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from scripts import release_updates as updater


OLD_DIGEST = "a" * 64
NEW_DIGEST = "b" * 64
BASE = "1" * 40
HEAD = "2" * 40
NEXT_HEAD = "3" * 40
APP_SLUG = "tap-updater"
BOT = f"{APP_SLUG}[bot]"
PACKAGES = {
    updater.FORMULA: f'  url "{updater.CLI_URL}0.2.0.tar.gz"\n  sha256 "{OLD_DIGEST}"\n  license "MIT"\n',
    updater.CASK: f'  version "0.2.0"\n  sha256 "{OLD_DIGEST}"\n  url "{updater.CASK_URL}"\n',
}


def releases(version="0.3.0", digest=NEW_DIGEST):
    return {path: updater.Release(version, digest) for path in PACKAGES}


class ReleaseTests(unittest.TestCase):
    def test_select_highest_published_stable_version(self):
        tags = [
            ("0.9.0", False, False),
            ("0.10.0", False, False),
            ("1.0.0", True, False),
            ("2.0.0", False, True),
            ("3.0.0-rc.1", False, False),
            ("v4.0.0", False, False),
        ]
        records = [
            {"tag_name": tag, "draft": draft, "prerelease": prerelease}
            for tag, draft, prerelease in tags
        ]
        with patch.object(updater, "api", return_value=[records[:1], records[1:]]):
            self.assertEqual(updater.latest_release(updater.CLI, "")["tag_name"], "0.10.0")

    def test_reconcile_both_packages_and_repeat_noop(self):
        result = updater.render(PACKAGES, releases())
        expected_formula = PACKAGES[updater.FORMULA].replace("0.2.0.tar.gz", "0.3.0.tar.gz")
        expected_cask = PACKAGES[updater.CASK].replace('version "0.2.0"', 'version "0.3.0"')
        self.assertEqual(result[updater.FORMULA], expected_formula.replace(OLD_DIGEST, NEW_DIGEST))
        self.assertEqual(result[updater.CASK], expected_cask.replace(OLD_DIGEST, NEW_DIGEST))
        self.assertEqual(updater.render(result, releases()), result)

    def test_reject_same_version_digest_substitution_and_rollback(self):
        for path, source in PACKAGES.items():
            with self.subTest(path=path):
                with self.assertRaisesRegex(ValueError, "digest changed"):
                    updater.render_package(path, source, updater.Release("0.2.0", NEW_DIGEST))
                with self.assertRaisesRegex(ValueError, "older than pinned"):
                    updater.render_package(path, source, updater.Release("0.1.0", OLD_DIGEST))

    def test_app_checksum_has_to_match_api_digest(self):
        filename = "Agents-App-0.3.0-universal.zip"
        url = f"https://github.com/{updater.APP}/releases/download/v0.3.0/{filename}"
        published = {
            "tag_name": "v0.3.0",
            "assets": [
                {"name": filename, "state": "uploaded", "browser_download_url": url,
                 "digest": f"sha256:{NEW_DIGEST}"},
                {"name": filename + ".sha256", "state": "uploaded", "browser_download_url": url + ".sha256"},
            ],
        }
        with patch.object(updater, "latest_release", return_value=published):
            with patch.object(updater, "download", return_value=f"{NEW_DIGEST}  {filename}\n".encode()):
                self.assertEqual(updater.app_release(), updater.Release("0.3.0", NEW_DIGEST))
            with patch.object(updater, "download", return_value=f"{OLD_DIGEST}  {filename}\n".encode()):
                with self.assertRaisesRegex(ValueError, "values disagree"):
                    updater.app_release()

    def test_noop_discovery_writes_no_plan(self):
        with TemporaryDirectory() as folder:
            plan = Path(folder) / "plan.json"
            output = Path(folder) / "out"
            pinned = updater.Release("0.2.0", OLD_DIGEST)
            with patch.dict(updater.os.environ, {"GITHUB_OUTPUT": str(output)}), patch.multiple(
                updater,
                heads=Mock(return_value=(BASE, None)),
                package_files=Mock(return_value=PACKAGES),
                cli_release=Mock(return_value=pinned),
                app_release=Mock(return_value=pinned),
            ):
                updater.prepare(plan)
            self.assertFalse(plan.exists())
            self.assertEqual(output.read_text(), "changed=false\n")


class ProposalTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.plan = Path(directory.name) / "plan.json"
        self.plan.write_text(json.dumps({
            "base": BASE, "releases": {path: updater.asdict(release) for path, release in releases().items()},
        }))
        self.desired = updater.render(PACKAGES, releases())
        self.heads = Mock()
        self.files = Mock()
        self.pull = Mock()
        self.api = Mock()
        self.merge = Mock()
        self.commit = Mock(return_value=NEXT_HEAD)
        self.verify = Mock(return_value=True)
        overrides = patch.multiple(
            updater, heads=self.heads, package_files=self.files, require_checks=Mock(),
            current_pull=self.pull, api=self.api, merge_if_ready=self.merge,
            create_commit=self.commit, verify_existing_branch=self.verify,
        )
        overrides.start()
        self.addCleanup(overrides.stop)

    def test_create_bootstrap_ref_and_signed_proposal(self):
        self.heads.side_effect = [(BASE, None), (BASE, None), (BASE, NEXT_HEAD)]
        self.files.return_value = PACKAGES
        self.pull.side_effect = [None, None, {"number": 7, "auto_merge": None}]
        updater.propose(self.plan, BOT)
        self.commit.assert_called_once_with(BASE, self.desired, BOT)
        self.assertEqual([request.kwargs["method"] for request in self.api.call_args_list], ["POST", "POST"])
        self.assertEqual(self.api.call_args_list[0].kwargs["payload"]["sha"], BASE)
        self.merge.assert_called_once_with(7, BASE, NEXT_HEAD, self.desired, BOT)

    def test_reconcile_existing_proposal_without_editing_it(self):
        self.heads.return_value = (BASE, HEAD)
        self.files.side_effect = [PACKAGES, self.desired]
        self.pull.return_value = {
            "number": 7, "auto_merge": None,
            "body": ("Verified published package updates. GitHub requires the tap checks before merging.\n\n"
                     f"- [`{updater.CLI}` 0.3.0](https://github.com/{updater.CLI}/releases/tag/0.3.0) "
                     f"with SHA-256 `{NEW_DIGEST}`\n"
                     f"- [`{updater.APP}` v0.3.0](https://github.com/{updater.APP}/releases/tag/v0.3.0) "
                     f"with SHA-256 `{NEW_DIGEST}`\n"),
            "title": updater.TITLE,
        }
        updater.propose(self.plan, BOT)
        self.verify.assert_called_once_with(BASE, HEAD, BOT)
        self.commit.assert_not_called()
        self.api.assert_not_called()
        self.merge.assert_called_once_with(7, BASE, HEAD, self.desired, BOT)

    def test_supersede_existing_proposal_without_resetting_branch(self):
        older = updater.render(PACKAGES, releases("0.2.1", "c" * 64))
        self.heads.side_effect = [(BASE, HEAD), (BASE, HEAD), (BASE, NEXT_HEAD)]
        self.files.side_effect = [PACKAGES, older]
        pull = {"number": 7, "auto_merge": None, "title": updater.TITLE, "body": "previous release"}
        self.pull.return_value = pull
        updater.propose(self.plan, BOT)
        self.verify.assert_called_once_with(BASE, HEAD, BOT)
        self.commit.assert_called_once_with(HEAD, self.desired, BOT)
        self.assertEqual(self.api.call_args.kwargs["method"], "PATCH")
        self.merge.assert_called_once_with(7, BASE, NEXT_HEAD, self.desired, BOT)

    def test_fast_forward_interrupted_bootstrap_ref_without_force(self):
        self.heads.side_effect = [(BASE, HEAD), (BASE, HEAD), (BASE, BASE), (BASE, NEXT_HEAD)]
        self.files.return_value = PACKAGES
        self.pull.side_effect = [None, None, {"number": 7, "auto_merge": None}]
        self.verify.return_value = False
        updater.propose(self.plan, BOT)
        self.api.assert_any_call(f"repos/{updater.TAP}/git/refs/heads/{updater.BRANCH}",
                                 method="PATCH", payload={"sha": BASE, "force": False})
        self.commit.assert_called_once_with(BASE, self.desired, BOT)

    def test_never_fast_forward_a_ref_with_an_open_proposal(self):
        self.heads.return_value = (BASE, HEAD)
        self.files.return_value = PACKAGES
        self.pull.return_value = {"number": 7}
        self.verify.return_value = False
        with self.assertRaisesRegex(ValueError, "previous default-branch"):
            updater.propose(self.plan, BOT)
        self.api.assert_not_called()
        self.commit.assert_not_called()

    def test_ref_changes_stop_the_proposal(self):
        self.heads.side_effect = [(BASE, None), (BASE, HEAD)]
        self.files.return_value = PACKAGES
        self.pull.return_value = None
        with self.assertRaisesRegex(ValueError, "ref changed"):
            updater.propose(self.plan, BOT)
        self.api.assert_not_called()
        self.commit.assert_not_called()
        self.merge.assert_not_called()


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.desired = updater.render(PACKAGES, releases())
        self.pull = {
            "state": "OPEN",
            "isDraft": False,
            "author": {"login": APP_SLUG, "__typename": "Bot"},
            "baseRef": {"name": updater.BASE, "target": {"oid": BASE}},
            "headRef": {"name": updater.BRANCH, "target": {"oid": HEAD}},
            "headRepository": {"nameWithOwner": updater.TAP},
            "autoMergeRequest": None,
            "mergeStateStatus": "CLEAN",
        }
        self.graphql = Mock(return_value={"repository": {"pullRequest": self.pull}})
        self.verify = Mock(return_value=True)
        self.files = Mock(return_value=self.desired)
        self.run = Mock()
        overrides = patch.multiple(
            updater, graphql=self.graphql, require_checks=Mock(),
            verify_existing_branch=self.verify, package_files=self.files,
        )
        overrides.start()
        self.addCleanup(overrides.stop)
        command = patch.object(updater.subprocess, "run", self.run)
        command.start()
        self.addCleanup(command.stop)

    def test_blocked_or_failing_checks_defer_the_merge(self):
        for state in ("BLOCKED", "UNSTABLE", "UNKNOWN"):
            with self.subTest(state=state):
                self.pull["mergeStateStatus"] = state
                updater.merge_if_ready(7, BASE, HEAD, self.desired, BOT)
        self.verify.assert_not_called()
        self.run.assert_not_called()

    def test_successful_checks_merge_only_the_revalidated_head(self):
        updater.merge_if_ready(7, BASE, HEAD, self.desired, BOT)
        self.assertEqual(self.graphql.call_count, 2)
        self.verify.assert_called_once_with(BASE, HEAD, BOT)
        self.files.assert_called_once_with(HEAD)
        self.run.assert_called_once_with(
            ["gh", "pr", "merge", "7", "--repo", updater.TAP, "--squash",
             "--match-head-commit", HEAD, "--subject", updater.TITLE, "--body", ""],
            check=True, timeout=90,
        )

    def test_base_or_head_movement_during_verification_prevents_merge(self):
        for moved_ref in ("baseRef", "headRef"):
            with self.subTest(moved_ref=moved_ref):
                moved = {**self.pull, moved_ref: {**self.pull[moved_ref], "target": {"oid": NEXT_HEAD}}}
                self.graphql.side_effect = [
                    {"repository": {"pullRequest": self.pull}},
                    {"repository": {"pullRequest": moved}},
                ]
                with self.assertRaisesRegex(ValueError, "refs changed"):
                    updater.merge_if_ready(7, BASE, HEAD, self.desired, BOT)
        self.run.assert_not_called()

    def test_wrong_app_or_human_author_stops_a_ready_merge(self):
        for login, kind in (("another-app", "Bot"), (APP_SLUG, "User")):
            with self.subTest(login=login, kind=kind):
                self.pull["author"] = {"login": login, "__typename": kind}
                with self.assertRaisesRegex(ValueError, "refs changed"):
                    updater.merge_if_ready(7, BASE, HEAD, self.desired, BOT)
        self.run.assert_not_called()

    def test_foreign_package_edits_stop_a_ready_merge(self):
        self.files.return_value = PACKAGES
        with self.assertRaisesRegex(ValueError, "does not match"):
            updater.merge_if_ready(7, BASE, HEAD, self.desired, BOT)
        self.run.assert_not_called()


class GitHubGuardTests(unittest.TestCase):
    def test_only_empty_ancestor_branch_is_safe_to_fast_forward(self):
        comparison = {"status": "behind", "merge_base_commit": {"sha": HEAD},
                      "ahead_by": 0, "commits": []}
        with patch.object(updater, "api", return_value=comparison):
            self.assertFalse(updater.verify_existing_branch(BASE, HEAD, BOT))
            comparison.update({"status": "diverged", "merge_base_commit": {"sha": "4" * 40}})
            with self.assertRaisesRegex(ValueError, "Unexpected commit"):
                updater.verify_existing_branch(BASE, HEAD, BOT)

    def test_reject_missing_required_cask_check(self):
        records = [{"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": context, "integration_id": 15368}
                                       for context in updater.REQUIRED_CHECKS - {"cask"}],
        }}]
        with patch.object(updater, "api", return_value=records):
            with self.assertRaisesRegex(ValueError, "requirements: cask"):
                updater.require_checks()

    def test_commit_sends_expected_head_and_verifies_signature(self):
        record = {"author": {"login": BOT, "type": "Bot"}, "parents": [{"sha": HEAD}], "commit": {
            "verification": {"verified": True}, "committer": {"email": "noreply@github.com"},
            "message": updater.TITLE,
        }}
        response = {"createCommitOnBranch": {"commit": {"oid": NEXT_HEAD}}}
        with patch.object(updater, "graphql", return_value=response) as graphql:
            with patch.object(updater, "api", return_value=record):
                self.assertEqual(updater.create_commit(HEAD, PACKAGES, BOT), NEXT_HEAD)
                self.assertEqual(graphql.call_args.kwargs["input"]["expectedHeadOid"], HEAD)
                record["commit"]["verification"]["verified"] = False
                with self.assertRaisesRegex(ValueError, "did not verify"):
                    updater.create_commit(HEAD, PACKAGES, BOT)
