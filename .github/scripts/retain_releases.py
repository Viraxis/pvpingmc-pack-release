"""Retire only obsolete generated releases whose replacement is verified active."""
import argparse
import base64
import hashlib
from datetime import datetime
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
DEV_FULL_TAG = re.compile(r"dev-pack-[0-9a-f]{40}")
# The first full Development release was built on main before the separate
# tracks were agreed. It is now a prerelease; preserve its immutable URL.
DEV_FULL_TRANSITION_TAG = "pack-cb2d29f7b227b2381054863614e74f2af305c23e"
DEV_TAG = re.compile(r"skyblockdev-tinkerer-preview-[0-9a-f]{40}")
EXPECTED_ASSETS = {
    "network": "pack.zip",
    "development": "pack.zip",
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
    if DEV_FULL_TAG.fullmatch(tag) or tag == DEV_FULL_TRANSITION_TAG:
        return "development"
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
            and (release["prerelease"] if group == "development"
                 else group == "dev_overlay" or not release["prerelease"]))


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
    required = {"network", "dev_overlay", "protected_tags"}
    if not required <= set(manifest) or set(manifest) - required - {"development"}:
        raise ValueError("Invalid active release manifest fields")
    for group in EXPECTED_ASSETS:
        item = manifest.get(group)
        # Until the proxy is verified on a full Development pack, keep every
        # Development candidate and do not make an unverified active claim.
        if group == "development" and item is None:
            continue
        allowed = {"tag", "sha1"}
        if group == "dev_overlay" and "retired_through" in item:
            allowed.add("retired_through")
            timestamp = item["retired_through"]
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", timestamp):
                raise ValueError("Invalid retired overlay timestamp")
            datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if set(item) != allowed:
            raise ValueError(f"Invalid {group} manifest fields")
        if not HEX40.fullmatch(item["sha1"]) or family(item["tag"]) != group:
            raise ValueError(f"Invalid active {group} tag/hash")
        if group == "development":
            immutable = DEV_FULL_TAG.fullmatch(item["tag"]) or item["tag"] == DEV_FULL_TRANSITION_TAG
        else:
            immutable = (PACK_TAG if group == "network" else DEV_TAG).fullmatch(item["tag"])
        if not immutable:
            raise ValueError(f"Active {group} must be immutable")
    if not isinstance(manifest["protected_tags"], list) or not all(
            isinstance(tag, str) and tag for tag in manifest["protected_tags"]):
        raise ValueError("Invalid protected tags")


def plan(releases, manifest):
    validate_manifest(manifest)
    by_tag = {r["tag_name"]: r for r in releases}
    if len(by_tag) != len(releases):
        raise ValueError("Duplicate release tags")
    retired_through = manifest["dev_overlay"].get("retired_through")
    protected = {manifest["network"]["tag"]}
    if not retired_through:
        protected.add(manifest["dev_overlay"]["tag"])
    if manifest.get("development"):
        protected.add(manifest["development"]["tag"])
    protected.update(manifest["protected_tags"])
    if not protected <= by_tag.keys():
        raise ValueError(f"Missing protected releases: {sorted(protected - by_tag.keys())}")
    retained = {}
    retire = []
    for group in EXPECTED_ASSETS:
        if group == "development" and not manifest.get("development"):
            continue
        if group == "dev_overlay" and retired_through:
            # The operator verified that Dev no longer requests a separate pack.
            # Deleting future Dev releases would be unsafe without a fresh decision;
            # only the known, retired generation (and any earlier overlays) is eligible.
            former = by_tag.get(manifest[group]["tag"])
            if former and former["published_at"] != retired_through:
                raise ValueError("Retired overlay publication timestamp changed")
            active, _, latest, latest_asset = retained["network"]
            if active["tag_name"] == latest["tag_name"] and latest_asset:
                retire.extend(r for r in releases if
                              family(r["tag_name"]) == group
                              and published_for_family(r, group)
                              and r["published_at"] <= retired_through
                              and r["tag_name"] not in protected
                              and not r.get("immutable", False))
            continue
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


def verify_zip(asset, sha1=None, url=None, shared_artwork=False):
    with urllib.request.urlopen(url or asset["browser_download_url"], timeout=60) as response:
        payload = response.read(asset["size"] + 1)
    if len(payload) != asset["size"] or "sha256:" + hashlib.sha256(payload).hexdigest() != asset["digest"]:
        raise ValueError("Unexpected downloaded pack size or SHA-256")
    if sha1 and hashlib.sha1(payload).hexdigest() != sha1:
        raise ValueError("Downloaded pack does not match deployed SHA-1")
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        if "pack.mcmeta" not in archive.namelist() or archive.testzip() is not None:
            raise ValueError("Invalid downloaded resource pack ZIP")
        if shared_artwork:
            # MassiveCore Dev recognizes shared menu artwork at gui_overlay >= 10.
            # Validate actual glyph definitions and all bitmap dependencies as well
            # as the declared feature version before retiring the separate overlay.
            meta = json.loads(archive.read("pack.mcmeta"))
            if meta["viraxis"]["features"]["gui_overlay"] < 10:
                raise ValueError("Network pack lacks shared Dev artwork capability")
            fonts = ["menu_frameless_r2", "shop_frameless_r1", "single_menu_header",
                     "tinkerer_split_header"]
            fonts += [f"{prefix}{row}" for prefix in
                      ("menu_r", "skill_ladder_slots_r", "spaced_buttons_r")
                      for row in range(1, 7)]
            for font in fonts:
                providers = json.loads(archive.read(f"assets/minecraft/font/{font}.json"))["providers"]
                bitmaps = [p for p in providers if p["type"] == "bitmap"]
                if not bitmaps:
                    raise ValueError(f"Missing shared artwork for {font}")
                for provider in bitmaps:
                    namespace, path = provider["file"].split(":")
                    png = archive.read(f"assets/{namespace}/textures/{path}")
                    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
                        raise ValueError(f"Invalid shared artwork texture for {font}")
                if font == "single_menu_header" and not any(
                        p["chars"][0].startswith("ABCDEFGH") for p in bitmaps):
                    raise ValueError("Missing original Dev header glyphs")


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
        verify_zip(asset, manifest[group]["sha1"],
                   shared_artwork=(group == "development" or
                                   group == "network" and bool(manifest["dev_overlay"].get("retired_through"))))
        print(f"Verified deployed {group}: {active['tag_name']}")
        if not latest_asset or latest["tag_name"] != active["tag_name"]:
            print(f"Preserving {group} history until latest publication is complete and deployed: {latest['tag_name']}")
    active_main, active_asset, latest_main, latest_asset = retained["network"]
    if latest_asset and latest_main["id"] != active_main["id"]:
        verify_zip(latest_asset)
    print(f"Retirement candidates ({len(retire)}): " + ", ".join(r["tag_name"] for r in retire))
    if not opts.apply:
        print("Dry run: no changes")
        return
    require_current(manifest)
    # GitHub Latest is the verified active Production release, not the newest
    # build or Development prerelease. The proxy still uses an immutable pin.
    designated = json.loads(gh_api("releases/latest"))
    if designated["id"] != active_main["id"]:
        gh_api(f"releases/{active_main['id']}", "--method", "PATCH", "-f", "make_latest=true")
    if json.loads(gh_api("releases/latest"))["id"] != active_main["id"]:
        raise ValueError("Latest production release could not be verified")
    verify_zip(active_asset, manifest["network"]["sha1"],
               url=f"https://github.com/{REPO}/releases/latest/download/pack.zip")
    # Re-fetch before any deletes: a publication, activation or manual edit during
    # downloads invalidates the snapshot. Never expand the original deletion set.
    fresh_retained, fresh_retire = plan(get_releases(), manifest)
    if {r["id"] for r in fresh_retire} != {r["id"] for r in retire}:
        raise ValueError("Release inventory changed; retry later")
    for group in retained:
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
