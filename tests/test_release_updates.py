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
    updater.FACET_FORMULA: f'  url "{updater.formula_url_prefix(updater.FACET_FORMULA)}0.2.0.tar.gz"\n  sha256 "{OLD_DIGEST}"\n  license "MIT"\n',
    updater.KAGO_FORMULA: f'  url "{updater.formula_url_prefix(updater.KAGO_FORMULA)}v0.2.0.tar.gz"\n  sha256 "{OLD_DIGEST}"\n  license "MIT"\n',
    updater.CASK: f'  version "0.2.0"\n  sha256 "{OLD_DIGEST}"\n  url "{updater.cask_url_template()}"\n',
}


def releases(version="0.3.0", digest=NEW_DIGEST):
    return {
        updater.FACET_FORMULA: updater.Release(version, digest, tag_name=version),
        updater.KAGO_FORMULA: updater.Release(version, digest, tag_name=f"v{version}"),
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
            self.assertEqual(updater.latest_release(updater.package_repo(updater.FACET_FORMULA))["tag_name"], "0.10.0")
        with patch.object(updater, "api", return_value=[[]]):
            self.assertIsNone(updater.latest_release(updater.package_repo(updater.FACET_FORMULA)))

    def test_app_release_uses_facet_archive_and_verified_checksum(self):
        filename = "Facet-0.3.0-universal.zip"
        url = f"https://github.com/kagome-sh/app/releases/download/v0.3.0/{filename}"
        release = {
            "tag_name": "v0.3.0",
            "assets": [
                {"name": filename, "browser_download_url": url, "state": "uploaded",
                 "digest": f"sha256:{NEW_DIGEST}"},
                {"name": f"{filename}.sha256", "browser_download_url": f"{url}.sha256", "state": "uploaded"},
            ],
        }
        with patch.dict(updater.os.environ, {
            "TAP_REPOSITORY": "kagome-sh/homebrew-tap",
            "GITHUB_SERVER_URL": "https://github.com",
        }), patch.object(updater, "latest_release", return_value=release) as latest, patch.object(
            updater, "download", return_value=f"{NEW_DIGEST}  {filename}\n".encode()
        ) as download:
            self.assertEqual(updater.app_release(), updater.Release("0.3.0", NEW_DIGEST, "v0.3.0"))
            latest.assert_called_once_with("kagome-sh/app", ("v",))
            download.assert_called_once_with(f"{url}.sha256")
            release["assets"][0]["digest"] = f"sha256:{OLD_DIGEST}"
            with self.assertRaisesRegex(ValueError, "SHA-256 values disagree"):
                updater.app_release()

    def test_reconcile_packages_and_bootstrap_from_empty(self):
        result = updater.render(PACKAGES, releases())
        expected_cask = PACKAGES[updater.CASK].replace('version "0.2.0"', 'version "0.3.0"')
        for path in updater.FORMULAE:
            expected_formula = PACKAGES[path].replace("0.2.0.tar.gz", "0.3.0.tar.gz")
            self.assertEqual(result[path], expected_formula.replace(OLD_DIGEST, NEW_DIGEST))
        self.assertEqual(result[updater.CASK], expected_cask.replace(OLD_DIGEST, NEW_DIGEST))
        self.assertEqual(updater.render(result, releases()), result)

        bootstrapped = updater.render(dict.fromkeys(updater.PACKAGES), releases())
        self.assertIn("class Facet < Formula", bootstrapped[updater.FACET_FORMULA])
        self.assertIn("class Kago < Formula", bootstrapped[updater.KAGO_FORMULA])
        self.assertIn('bin.install ".build/release/kago"', bootstrapped[updater.KAGO_FORMULA])
        self.assertIn('app "Facet.app"', bootstrapped[updater.CASK])
        self.assertIn('cask "facet" do', bootstrapped[updater.CASK])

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
                package_files=Mock(return_value=dict.fromkeys(updater.PACKAGES)),
                formula_release=Mock(return_value=None),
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
            with patch.object(updater, "package_files", return_value=dict.fromkeys(updater.PACKAGES)):
                updater.stage(plan, staged)
            self.assertEqual({str(path.relative_to(staged)) for path in staged.rglob("*.rb")},
                             set(updater.PACKAGES))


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
