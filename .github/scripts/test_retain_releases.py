import copy
import unittest
from retain_releases import plan, DEV_FULL_TRANSITION_TAG

def release(tag, id, name="pack.zip", *, draft=False, prerelease=False,
            immutable=False, uploaded=True):
    return {
        "id": id,
        "tag_name": tag,
        "published_at": f"2026-12-{id:02d}T00:00:00Z",
        "draft": draft,
        "prerelease": prerelease,
        "immutable": immutable,
        "assets": [{
            "name": name, "state": "uploaded" if uploaded else "new",
            "size": 99, "digest": "sha256:" + "f"*64,
            "browser_download_url": f"https://github.com/Viraxis/pvpingmc-pack-release/releases/download/{tag}/{name}",
        }],
    }

OLD = "pack-" + "a"*40
ACTIVE = "pack-" + "b"*40
NEW = "pack-" + "c"*40
DEV_OLD = "skyblockdev-tinkerer-preview-" + "d"*40
DEV_ACTIVE = "skyblockdev-tinkerer-preview-" + "e"*40
MANIFEST = {"network":{"tag": ACTIVE,"sha1":"b"*40},
            "dev_overlay":{"tag": DEV_ACTIVE,"sha1":"e"*40},
            "protected_tags":[]}

class RetentionTest(unittest.TestCase):
    def setUp(self):
        self.rs = [release(OLD, 1), release(ACTIVE, 5),
                   release(DEV_OLD, 2, "skyblockdev-tinkerer-preview.zip", prerelease=True),
                   release(DEV_ACTIVE, 6, "skyblockdev-tinkerer-preview.zip", prerelease=True)]
        self.manifest = copy.deepcopy(MANIFEST)
    def retired(self):
        return {r["tag_name"] for r in plan(self.rs, self.manifest)[1]}
    def test_keep_exact_deployed_releases(self):
        self.assertEqual(self.retired(), {OLD, DEV_OLD})
    def test_keep_network_history_if_newest_not_active(self):
        self.rs.append(release(NEW, 7))
        self.assertEqual(self.retired(), {DEV_OLD})
    def test_incomplete_published_pack_blocks_family_pruning(self):
        self.rs.append(release(NEW, 7, uploaded=False))
        self.assertEqual(self.retired(), {DEV_OLD})
    def test_draft_prerelease_unknown_and_immutable_untouched(self):
        self.rs.extend([release(NEW, 7, draft=True),
                        release("pack-"+"8"*40, 3, prerelease=True),
                        release("pack-"+"9"*40, 4, immutable=True),
                        release("unrelated", 3)])
        self.assertEqual(self.retired(), {OLD, DEV_OLD})
    def test_new_dev_prerelease_preserves_deployed_overlay_history(self):
        self.rs.append(release("skyblockdev-tinkerer-preview-"+"1"*40, 8,
                               "skyblockdev-tinkerer-preview.zip", prerelease=True))
        self.assertEqual(self.retired(), {OLD})
    def test_keep_protected_rollback(self):
        self.manifest["protected_tags"].append(OLD)
        self.assertEqual(self.retired(), {DEV_OLD})
    def test_bad_or_missing_active_aborts(self):
        self.rs[1]["assets"][0]["state"]="new"
        with self.assertRaises(ValueError):
            self.retired()
        self.rs.pop(1)
        with self.assertRaises(ValueError):
            self.retired()
    def test_retired_dev_overlay_is_removed(self):
        self.manifest["dev_overlay"]["retired_through"] = "2026-12-06T00:00:00Z"
        self.assertEqual(self.retired(), {OLD, DEV_OLD, DEV_ACTIVE})
        self.rs = [r for r in self.rs if r["tag_name"] not in {DEV_OLD, DEV_ACTIVE}]
        self.assertEqual(self.retired(), {OLD})
    def test_new_dev_overlay_after_retirement_is_preserved(self):
        self.manifest["dev_overlay"]["retired_through"] = "2026-12-06T00:00:00Z"
        self.rs.append(release("skyblockdev-tinkerer-preview-"+"1"*40, 8,
                               "skyblockdev-tinkerer-preview.zip", prerelease=True))
        self.assertEqual(self.retired(), {OLD, DEV_OLD, DEV_ACTIVE})
    def test_retirement_waits_for_network_activation(self):
        self.manifest["dev_overlay"]["retired_through"] = "2026-12-06T00:00:00Z"
        self.rs.append(release(NEW, 7))
        self.assertEqual(self.retired(), set())
    def test_retirement_rejects_mismatched_timestamp(self):
        self.manifest["dev_overlay"]["retired_through"] = "2026-12-05T00:00:00Z"
        with self.assertRaises(ValueError):
            self.retired()
    def test_missing_protected_aborts(self):
        self.manifest["protected_tags"].append("missing")
        with self.assertRaises(ValueError):
            self.retired()
    def test_legacy_latest_alias_only_pruned_when_unprotected(self):
        self.rs.append(release("latest",3))
        self.assertEqual(self.retired(),{OLD,DEV_OLD,"latest"})
        self.manifest["protected_tags"].append("latest")
        self.assertEqual(self.retired(),{OLD,DEV_OLD})

    def test_pending_full_dev_track_is_preserved_without_activation(self):
        self.manifest["development"]=None
        self.rs.append(release(DEV_FULL_TRANSITION_TAG,7,prerelease=True))
        self.rs.append(release("dev-pack-"+"f"*40,8,prerelease=True))
        self.assertEqual(self.retired(), {OLD,DEV_OLD})
    def test_active_full_dev_and_production_prune_independently(self):
        first=DEV_FULL_TRANSITION_TAG
        current="dev-pack-"+"f"*40
        self.manifest["development"]={"tag":current,"sha1":"a"*40}
        self.rs.extend([release(first,7,prerelease=True),release(current,8,prerelease=True)])
        self.assertEqual(self.retired(), {OLD,DEV_OLD,first})
        self.assertEqual(plan(self.rs,self.manifest)[0]["development"][0]["tag_name"],current)
    def test_transition_release_can_be_active(self):
        self.rs.append(release(DEV_FULL_TRANSITION_TAG,7,prerelease=True))
        self.manifest["development"]={"tag":DEV_FULL_TRANSITION_TAG,"sha1":"a"*40}
        self.assertEqual(self.retired(),{OLD,DEV_OLD})
    def test_newer_dev_candidate_preserves_dev_history_only(self):
        first=DEV_FULL_TRANSITION_TAG
        current="dev-pack-"+"f"*40
        self.manifest["development"]={"tag":current,"sha1":"a"*40}
        self.rs.extend([release(first,7,prerelease=True),release(current,8,prerelease=True),
                        release("dev-pack-"+"1"*40,9,prerelease=True)])
        self.assertEqual(self.retired(),{OLD,DEV_OLD})
    def test_incomplete_new_dev_preserves_history(self):
        first=DEV_FULL_TRANSITION_TAG
        self.rs.extend([release(first,7,prerelease=True),
                        release("dev-pack-"+"1"*40,9,prerelease=True,uploaded=False)])
        self.manifest["development"]={"tag":first,"sha1":"a"*40}
        self.assertEqual(self.retired(),{OLD,DEV_OLD})
    def test_full_dev_must_be_prerelease_and_full_pack(self):
        self.manifest["development"]={"tag":DEV_FULL_TRANSITION_TAG,"sha1":"a"*40}
        self.rs.append(release(DEV_FULL_TRANSITION_TAG,7,prerelease=False))
        with self.assertRaises(ValueError): self.retired()
        self.rs[-1]=release(DEV_FULL_TRANSITION_TAG,7,"skyblockdev-tinkerer-preview.zip",prerelease=True)
        with self.assertRaises(ValueError): self.retired()
    def test_production_cannot_be_dev_manifest_entry(self):
        self.manifest["development"]={"tag":ACTIVE,"sha1":"a"*40}
        with self.assertRaises(ValueError): self.retired()
    def test_dev_cannot_be_network_manifest_entry(self):
        self.manifest["network"]={"tag":DEV_FULL_TRANSITION_TAG,"sha1":"a"*40}
        with self.assertRaises(ValueError): self.retired()
    def test_dev_rollback_protected(self):
        current="dev-pack-"+"f"*40
        self.manifest["development"]={"tag":current,"sha1":"a"*40}
        self.manifest["protected_tags"]=[DEV_FULL_TRANSITION_TAG]
        self.rs.extend([release(DEV_FULL_TRANSITION_TAG,7,prerelease=True),release(current,8,prerelease=True)])
        self.assertEqual(self.retired(),{OLD,DEV_OLD})

if __name__ == "__main__":
    unittest.main()
