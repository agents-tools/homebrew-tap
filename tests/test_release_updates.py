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
    updater.FORMULA: f'  url "{updater.cli_url_prefix()}0.2.0.tar.gz"\n  sha256 "{OLD_DIGEST}"\n  license "MIT"\n',
    updater.CASK: f'  version "0.2.0"\n  sha256 "{OLD_DIGEST}"\n  url "{updater.cask_url_template()}"\n',
}


def releases(version="0.3.0", digest=NEW_DIGEST):
    return {
        updater.FORMULA: updater.Release(version, digest, tag_name=version),
        updater.CASK: updater.Release(version, digest, tag_name=f"v{version}"),
    }


class ReleaseTests(unittest.TestCase):
    def test_select_highest_published_stable_version_and_empty_noop(self):
        tags = [
            ("0.9.0", False, False),
            ("0.10.0", False, False),
            ("1.0.0", True, False),
            ("2.0.0", False, True),
            ("3.0.0-rc.1", False, False),
        ]
        records = [
            {"tag_name": tag, "draft": draft, "prerelease": prerelease}
            for tag, draft, prerelease in tags
        ]
        with patch.object(updater, "api", return_value=[records[:1], records[1:]]):
            self.assertEqual(updater.latest_release(updater.cli_repo())["tag_name"], "0.10.0")
        with patch.object(updater, "api", return_value=[[]]):
            self.assertIsNone(updater.latest_release(updater.cli_repo()))

    def test_reconcile_both_packages_and_bootstrap_from_empty(self):
        result = updater.render(PACKAGES, releases())
        expected_formula = PACKAGES[updater.FORMULA].replace("0.2.0.tar.gz", "0.3.0.tar.gz")
        expected_cask = PACKAGES[updater.CASK].replace('version "0.2.0"', 'version "0.3.0"')
        self.assertEqual(result[updater.FORMULA], expected_formula.replace(OLD_DIGEST, NEW_DIGEST))
        self.assertEqual(result[updater.CASK], expected_cask.replace(OLD_DIGEST, NEW_DIGEST))
        self.assertEqual(updater.render(result, releases()), result)

        bootstrapped = updater.render({updater.FORMULA: None, updater.CASK: None}, releases())
        self.assertIn("class Agents < Formula", bootstrapped[updater.FORMULA])
        self.assertIn('cask "agents-app" do', bootstrapped[updater.CASK])

    def test_reject_same_version_digest_substitution_and_rollback(self):
        for path, source in PACKAGES.items():
            with self.subTest(path=path):
                with self.assertRaisesRegex(ValueError, "digest changed"):
                    updater.render_package(path, source, updater.Release("0.2.0", NEW_DIGEST))
                with self.assertRaisesRegex(ValueError, "older than pinned"):
                    updater.render_package(path, source, updater.Release("0.1.0", OLD_DIGEST))

    def test_zero_upstream_releases_is_clean_noop(self):
        with TemporaryDirectory() as folder:
            plan = Path(folder) / "plan.json"
            output = Path(folder) / "out"
            with patch.dict(updater.os.environ, {"GITHUB_OUTPUT": str(output)}), patch.multiple(
                updater,
                heads=Mock(return_value=(BASE, None)),
                package_files=Mock(return_value={updater.FORMULA: None, updater.CASK: None}),
                cli_release=Mock(return_value=None),
                app_release=Mock(return_value=None),
            ):
                updater.discover(plan)
            self.assertFalse(plan.exists())
            self.assertEqual(output.read_text(), "changed=false\n")

    def test_stage_writes_candidate_files(self):
        with TemporaryDirectory() as folder:
            plan = Path(folder) / "plan.json"
            staged = Path(folder) / "staged"
            plan.write_text(json.dumps({
                "base": BASE,
                "releases": {path: updater.asdict(rel) for path, rel in releases().items()},
            }))
            with patch.object(updater, "package_files", return_value={updater.FORMULA: None, updater.CASK: None}):
                updater.stage(plan, staged)
            self.assertTrue((staged / updater.FORMULA).is_file())
            self.assertTrue((staged / updater.CASK).is_file())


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
        self.auto_merge = Mock()
        self.commit = Mock(return_value=NEXT_HEAD)
        self.verify = Mock(return_value=True)
        overrides = patch.multiple(
            updater, heads=self.heads, package_files=self.files, require_checks=Mock(),
            current_pull=self.pull, api=self.api, enable_auto_merge=self.auto_merge,
            create_commit=self.commit, verify_existing_branch=self.verify,
        )
        overrides.start()
        self.addCleanup(overrides.stop)

    def test_create_proposal_and_enable_auto_merge(self):
        self.heads.side_effect = [(BASE, None), (BASE, None), (BASE, NEXT_HEAD)]
        self.files.return_value = PACKAGES
        self.pull.side_effect = [None, None, {"number": 7, "auto_merge": None}]
        updater.propose(self.plan, BOT)
        self.commit.assert_called_once_with(BASE, self.desired, BOT)
        self.assertEqual([request.kwargs["method"] for request in self.api.call_args_list], ["POST", "POST"])
        self.auto_merge.assert_called_once_with(7)
