import runpy
import unittest
from pathlib import Path
from unittest.mock import Mock, call

promote = runpy.run_path(str(Path(__file__).resolve().parents[1] / ".github/promote-major-tag.py"))["promote"]
REPO = "ThanhNguyxnOrg/cp-sync"
PREFIX = f"repos/{REPO}"
SHA = "a" * 40
TARGET = {"type": "commit", "sha": SHA}


def release(tag, *, draft=False, prerelease=False):
    return {"tag_name": tag, "draft": draft, "prerelease": prerelease}


class ReleaseTagTest(unittest.TestCase):
    def test_only_published_stable_semver_tags_are_eligible(self):
        request = Mock()
        for event in (release("v1.0.7", draft=True), release("v1.0.7", prerelease=True),
                      release("v1.0.7-rc.1"), release("v1"), release("v1.04.0")):
            promote(REPO, event, request)
        request.assert_not_called()

    def test_older_event_moves_alias_to_latest_stable_same_major(self):
        request = Mock(side_effect=[
            [[release("v1.9.0"), release("v1.11.0", draft=True), release("v2.0.0")],
             [release("v1.10.0"), release("v1.12.0", prerelease=True)]],
            {"object": {"type": "tag", "sha": "b" * 40}},
            {"object": TARGET},
            [{"ref": "refs/tags/v1", "object": {"type": "commit", "sha": "c" * 40}}],
            {},
        ])
        promote(REPO, release("v1.9.0"), request)
        self.assertEqual(request.call_args_list, [
            call(f"{PREFIX}/releases?per_page=100", paginate=True),
            call(f"{PREFIX}/git/ref/tags/v1.10.0"),
            call(f"{PREFIX}/git/tags/" + "b" * 40),
            call(f"{PREFIX}/git/matching-refs/tags/v1"),
            call(f"{PREFIX}/git/refs/tags/v1", method="PATCH", body={"sha": SHA, "force": True}),
        ])

    def test_creates_new_major_once(self):
        event = release("v2.0.0")
        release_ref = {"ref": "refs/tags/v2.0.0", "object": TARGET}
        alias_ref = {"ref": "refs/tags/v2", "object": TARGET | {"url": "alias-url"}}
        request = Mock(side_effect=[
            [[event]], {"object": TARGET}, [release_ref], {},
            [[event]], {"object": TARGET}, [release_ref, alias_ref],
        ])
        promote(REPO, event, request)
        promote(REPO, event, request)
        writes = [item for item in request.call_args_list if "method" in item.kwargs]
        self.assertEqual(writes, [
            call(f"{PREFIX}/git/refs", method="POST", body={"ref": "refs/tags/v2", "sha": SHA}),
        ])
