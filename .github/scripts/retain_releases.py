"""Retire only obsolete generated releases whose replacement is verified active."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import urllib.request
import zipfile

REPO = "Viraxis/pvpingmc-pack-release"
MANIFEST = Path(__file__).resolve().parents[1] / "active-releases.json"
HEX40 = re.compile(r"[0-9a-f]{40}")
PACK_TAG = re.compile(r"pack-[0-9a-f]{40}")
DEV_TAG = re.compile(r"skyblockdev-tinkerer-preview-[0-9a-f]{40}")
EXPECTED_ASSETS = {
    "network": "pack.zip",
    "dev_overlay": "skyblockdev-tinkerer-preview.zip",
}


def gh_api(path, *args):
    return subprocess.check_output(["gh", "api", f"repos/{REPO}/{path}", *args], text=True)


def get_releases():
    return [
        release
        for page in json.loads(gh_api("releases?per_page=100", "--paginate", "--slurp"))
        for release in page
    ]


def family(tag):
    if PACK_TAG.fullmatch(tag) or tag == "latest":
        return "network"
    if DEV_TAG.fullmatch(tag) or tag == "skyblock-dev-menu-tiles-v1":
        return "dev_overlay"
    return None


def order(release):
    return release["published_at"], release["id"]


def published_for_family(release, group):
    # Dev overlays are intentionally published as GitHub prereleases.
    return (not release["draft"] and bool(release["published_at"])
            and (group == "dev_overlay" or not release["prerelease"]))


def complete_asset(release, group):
    """A complete, digest-bearing asset is required before replacing an active pack."""
    if not published_for_family(release, group):
        return None
    assets = release["assets"]
    matching = [a for a in assets if a["name"] == EXPECTED_ASSETS[group]]
    if len(matching) != 1:
        return None
    asset = matching[0]
    digest = asset.get("digest") or ""
    expected_url = f"https://github.com/{REPO}/releases/download/{release['tag_name']}/{asset['name']}"
    if (asset["state"] != "uploaded" or asset["size"] <= 0
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
            or asset["browser_download_url"] != expected_url):
        return None
    return asset


def validate_manifest(manifest):
    if set(manifest) != {"network", "dev_overlay", "protected_tags"}:
        raise ValueError("Invalid active release manifest fields")
    for group in EXPECTED_ASSETS:
        item = manifest[group]
        if set(item) != {"tag", "sha1"}:
            raise ValueError(f"Invalid {group} manifest fields")
        if not HEX40.fullmatch(item["sha1"]) or family(item["tag"]) != group:
            raise ValueError(f"Invalid active {group} tag/hash")
        if not (PACK_TAG if group == "network" else DEV_TAG).fullmatch(item["tag"]):
            raise ValueError(f"Active {group} must be immutable")
    if not isinstance(manifest["protected_tags"], list) or not all(
            isinstance(tag, str) and tag for tag in manifest["protected_tags"]):
        raise ValueError("Invalid protected tags")


def plan(releases, manifest):
    validate_manifest(manifest)
    by_tag = {r["tag_name"]: r for r in releases}
    if len(by_tag) != len(releases):
        raise ValueError("Duplicate release tags")
    protected = {manifest[group]["tag"] for group in EXPECTED_ASSETS}
    protected.update(manifest["protected_tags"])
    if not protected <= by_tag.keys():
        raise ValueError(f"Missing protected releases: {sorted(protected - by_tag.keys())}")
    retained = {}
    retire = []
    for group in EXPECTED_ASSETS:
        active = by_tag[manifest[group]["tag"]]
        active_asset = complete_asset(active, group)
        if not active_asset:
            raise ValueError(f"Incomplete active {group} release: {active['tag_name']}")
        # Include incomplete published releases in the ordering; do not prune the family
        # while the publisher is still uploading a replacement or its digest is unavailable.
        candidates = [r for r in releases if family(r["tag_name"]) == group and published_for_family(r, group)]
        latest = max(candidates, key=order)
        latest_asset = complete_asset(latest, group)
        retained[group] = (active, active_asset, latest, latest_asset)
        if latest["tag_name"] != active["tag_name"] or not latest_asset:
            continue
        retire.extend(r for r in candidates
                      if r["tag_name"] not in protected and order(r) < order(active)
                      and not r.get("immutable", False))
    return retained, retire


def verify_zip(asset, sha1=None, url=None):
    with urllib.request.urlopen(url or asset["browser_download_url"], timeout=60) as response:
        payload = response.read(asset["size"] + 1)
    if len(payload) != asset["size"] or "sha256:" + hashlib.sha256(payload).hexdigest() != asset["digest"]:
        raise ValueError("Unexpected downloaded pack size or SHA-256")
    if sha1 and hashlib.sha1(payload).hexdigest() != sha1:
        raise ValueError("Downloaded pack does not match deployed SHA-1")
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        if "pack.mcmeta" not in archive.namelist() or archive.testzip() is not None:
            raise ValueError("Invalid downloaded resource pack ZIP")


def current_manifest():
    result = json.loads(gh_api("contents/.github/active-releases.json?ref=main"))
    return json.loads(base64.b64decode(result["content"]))


def require_current(manifest):
    if current_manifest() != manifest:
        raise ValueError("Active release manifest changed; retry after deployment is confirmed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Apply verified retirement")
    opts = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text())
    releases = get_releases()
    retained, retire = plan(releases, manifest)
    for group, (active, asset, latest, latest_asset) in retained.items():
        verify_zip(asset, manifest[group]["sha1"])
        print(f"Verified deployed {group}: {active['tag_name']}")
        if not latest_asset or latest["tag_name"] != active["tag_name"]:
            print(f"Preserving {group} history until latest publication is complete and deployed: {latest['tag_name']}")
    latest_main = retained["network"][2]
    latest_asset = retained["network"][3]
    if latest_asset:
        verify_zip(latest_asset)
    print(f"Retirement candidates ({len(retire)}): " + ", ".join(r["tag_name"] for r in retire))
    if not opts.apply:
        print("Dry run: no changes")
        return
    require_current(manifest)
    if latest_asset:
        # Make the actual newest complete network pack GitHub's designated latest release.
        # This does not alter any SHA-pinned client download URL.
        designated = json.loads(gh_api("releases/latest"))
        if designated["id"] != latest_main["id"]:
            gh_api(f"releases/{latest_main['id']}", "--method", "PATCH", "-f", "make_latest=true")
        if json.loads(gh_api("releases/latest"))["id"] != latest_main["id"]:
            raise ValueError("Latest release could not be verified")
        verify_zip(latest_asset, url=f"https://github.com/{REPO}/releases/latest/download/pack.zip")
    # Re-fetch before any deletes: a publication, activation or manual edit during
    # downloads invalidates the snapshot. Never expand the original deletion set.
    fresh_retained, fresh_retire = plan(get_releases(), manifest)
    if {r["id"] for r in fresh_retire} != {r["id"] for r in retire}:
        raise ValueError("Release inventory changed; retry later")
    for group in EXPECTED_ASSETS:
        def fingerprint(pair):
            active, active_asset, latest, latest_asset = pair
            def asset_identity(asset):
                return None if asset is None else tuple(asset[k] for k in ("id", "size", "digest", "state", "browser_download_url"))
            return active["id"], asset_identity(active_asset), latest["id"], asset_identity(latest_asset)
        if fingerprint(fresh_retained[group]) != fingerprint(retained[group]):
            raise ValueError("Active or latest publication changed; retry later")
    for release in retire:
        require_current(manifest)
        gh_api(f"releases/{release['id']}", "--method", "DELETE")
        print(f"Retired release {release['tag_name']} (Git tag preserved)")
    remaining = get_releases()
    if {r["id"] for r in retire} & {r["id"] for r in remaining}:
        raise ValueError("Some retired releases are still listed")
    print(f"Verified {len(remaining)} releases remain")


if __name__ == "__main__":
    main()
