# PvPingMC Resource Pack

Official full resource pack releases for PvPingMC.

- Server: play.pvpingmc.net
- Website: https://pvpingmc.net
- Discord: https://pvpingmc.net/discord

## Independent full-pack release tracks

| Track | Immutable tag | GitHub release | Source branch |
| --- | --- | --- | --- |
| Production | `pack-<source SHA>` | Stable, designated Latest only once activated | `main` |
| Development | `dev-pack-<source SHA>` | Prerelease | `development/full-pack` |

Both use `pack.zip`: complete, validated resource packs in this repository.
The first full Dev prerelease retains the previous immutable `pack-cb2d29f7b227b2381054863614e74f2af305c23e` tag as a transitional exception.
The retired legacy Dev overlay is not the new full pack.

Source pushes build and validate without releasing. Dispatch the source workflow
on the appropriate branch with publish enabled. A previously used release tag
or asset must never be overwritten. Merge a tested change into `main` to
promote it; explicitly publish and verify the new Production ZIP before switch.

## Activation and release retention

Configure an exact release URL and verify its SHA-1, downloaded bytes, and loaded
proxy state in the corresponding environment. Never use Latest as a runtime URL.
Only after activation, update the matching tag and SHA-1 in
`.github/active-releases.json`. A null development value means no activated
full Development release has been verified and all Development candidates stay
available. Use `protected_tags` for rollback or other pinned consumers.

GitHub's Latest designation follows the independently verified active
Production manifest, never an unactivated Production build or Dev prerelease.
A release publication alone is not an activation. The cleanup workflow keeps
active releases for both tracks, retains history when a newer candidate exists
but is not activated, and only retires older generated releases of the same
track after its newest complete release is recorded as active. Drafts, unknown
releases, immutable releases and protected tags are never deleted. Git tags are
preserved. A dry run is available before any cleanup.

The former backend-only artwork overlay was consolidated and has a retired
timestamp in the manifest; the historical cleanup safeguards remain in place.
