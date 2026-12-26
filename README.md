# PvPingMC Resource Pack

Official resource pack release repository for **PvPingMC**.

## Server Information

**Server IP:** `play.pvpingmc.net`  
**Website:** https://pvpingmc.net  
**Discord:** https://pvpingmc.net/discord

## Release retention

Each deployed resource pack is pinned by its immutable tag and exact SHA-1.
The public network pack and the separate Dev artwork overlay are tracked in
`.github/active-releases.json`; neither is removed while in use. After a new
pack has been activated and its configured client SHA-1 verified, update the
matching tag and SHA-1 in this manifest. Publishing alone does not prove
activation, so history for that pack family is preserved until the newest
complete publication is recorded as deployed. Keep any additional in-use or
rollback releases in `protected_tags` until retired.

The retention workflow verifies downloadable ZIP contents and hashes, then
marks the newest complete network pack as GitHub's latest. It only deletes
older generated releases within an activated family, preserving their Git
tags. Unrelated, draft, network prerelease and immutable releases are untouched.
Development overlay prereleases are eligible only after their verified activation.
Use the workflow's default dry run to preview candidates without mutations.

The optional Dev-only overlay was incorporated into the shared network pack.
After checking the actual Dev server no longer requests that separate ZIP,
its manifest records the retired generation's publication timestamp as
`dev_overlay.retired_through` (the old tag and SHA-1 remain for audit). Cleanup
verifies the deployed network pack includes shared GUI artwork and only then
retires overlay releases at or before that timestamp. A newer independently
published overlay is preserved until an operator verifies its disposition.
