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
BOT = "tap-updater[bot]"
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
        self.verify = Mock()
        overrides = patch.multiple(
            updater, heads=self.heads, package_files=self.files, require_checks=Mock(),
            current_pull=self.pull, api=self.api, merge_command=self.merge,
            create_commit=self.commit, verify_existing_branch=self.verify,
        )
        overrides.start()
        self.addCleanup(overrides.stop)

    def test_create_bootstrap_ref_signed_proposal_and_auto_merge(self):
        self.heads.side_effect = [(BASE, None), (BASE, None), (BASE, NEXT_HEAD), (BASE, NEXT_HEAD)]
        self.files.return_value = PACKAGES
        self.pull.side_effect = [None, None, {"number": 7, "auto_merge": None}]
        updater.propose(self.plan, BOT)
        self.commit.assert_called_once_with(BASE, self.desired, BOT)
        self.assertEqual([request.kwargs["method"] for request in self.api.call_args_list], ["POST", "POST"])
        self.assertEqual(self.api.call_args_list[0].kwargs["payload"]["sha"], BASE)
        self.merge.assert_called_once_with(7, "--auto", "--squash", "--match-head-commit", NEXT_HEAD,
                                           "--subject", updater.TITLE, "--body", "")

    def test_identical_proposal_keeps_branch_pull_and_auto_merge(self):
        self.heads.return_value = (BASE, HEAD)
        self.files.side_effect = [PACKAGES, self.desired]
        self.pull.return_value = {
            "number": 7, "auto_merge": {"merge_method": "squash"},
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
        self.merge.assert_not_called()

    def test_supersede_existing_proposal_without_resetting_branch(self):
        older = updater.render(PACKAGES, releases("0.2.1", "c" * 64))
        self.heads.side_effect = [(BASE, HEAD), (BASE, HEAD), (BASE, HEAD), (BASE, NEXT_HEAD), (BASE, NEXT_HEAD)]
        self.files.side_effect = [PACKAGES, older]
        pull = {"number": 7, "auto_merge": None, "title": updater.TITLE, "body": "previous release"}
        self.pull.side_effect = [{**pull, "auto_merge": {"merge_method": "squash"}}, pull, pull]
        updater.propose(self.plan, BOT)
        self.verify.assert_called_once_with(BASE, HEAD, BOT)
        self.commit.assert_called_once_with(HEAD, self.desired, BOT)
        self.assertEqual(self.api.call_args.kwargs["method"], "PATCH")
        self.assertEqual(self.merge.call_args_list[0].args, (7, "--disable-auto"))
        self.assertEqual(self.merge.call_args_list[1].args[1:5],
                         ("--auto", "--squash", "--match-head-commit", NEXT_HEAD))

    def test_ref_changes_stop_the_proposal(self):
        self.heads.side_effect = [(BASE, None), (BASE, HEAD)]
        self.files.return_value = PACKAGES
        self.pull.return_value = None
        with self.assertRaisesRegex(ValueError, "ref changed"):
            updater.propose(self.plan, BOT)
        self.api.assert_not_called()
        self.commit.assert_not_called()
        self.merge.assert_not_called()


class GitHubGuardTests(unittest.TestCase):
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
