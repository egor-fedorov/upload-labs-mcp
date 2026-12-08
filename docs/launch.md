# Publishing Upload Labs MCP

## Prepare the release candidate

When updating the package version, update the tagged repository links, companion install pins and wheel filename in the README and Workshop description. The candidate build checks these against the version in `pyproject.toml` before packaging.

1. Configure the GitHub environment `pypi` for `v*` tags. In the PyPI owner's [account publishing settings](https://pypi.org/manage/account/publishing/), add a new pending GitHub publisher for PyPI project `upload-labs-mcp`, owner `egor-fedorov`, repository `upload-labs-mcp`, workflow `publish-pypi.yml` and environment `pypi`. The first successful upload creates the project. A publisher added in an existing project's settings authorizes releases of that project. [Trusted Publishing setup](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
2. On the release branch build the ZIP and wheel twice, record the digests under **Release artifacts** in the [verification record](rc-plan.md), and run the installed pair in the real game. Push the candidate to `release/0.1.0` for the packaged Windows/Linux CI matrix. Check that the release commit contains current `origin/main` so main can fast-forward.
3. After the maintainer approves publication, date the changelog and finalize the verification record. Recheck the release commit and hashes. Stop for another build and review if package inputs changed.

## Publish the same files on all three channels

1. Tag the verified commit `v0.1.0` and push the tag. Actions tests the tagged pair and creates a draft GitHub Release. Download its ZIP, wheel and SHA256SUMS, compare against the reviewed digests, then publish the GitHub Release.
2. Fast-forward `main` to that tested commit and push it. Verify the default README installation section opens. If main has diverged, resolve the integration before continuing.
3. Run `gh workflow run publish-pypi.yml --ref v0.1.0`. The workflow fetches the public GitHub wheel, verifies it against the audited hash at the tag, and uploads just that wheel using OIDC. A retry accepts an existing identical file. A digest conflict stops publication. The last job checks the public PyPI digest and launches the exact version in a clean environment. A failed PyPI check keeps the Workshop item private while the GitHub wheel remains available.
4. For Steam, run the staging tool from the matching tag with assets downloaded into a fresh directory. Public staging verifies the ZIP and wheel against the reviewed digests for this release. The default prepares a private item update.

```sh
set -e
release_dir=$(mktemp -d)
gh release download v0.1.0 --dir "$release_dir" \
  --pattern EgorFedorov-UploadLabsMCP.zip --pattern '*.whl' --pattern SHA256SUMS
python scripts/stage_workshop.py --pair "$release_dir" --out "$release_dir/workshop" --public
```

From an authenticated SteamCMD session, run `workshop_build_item` with the absolute path to the printed VDF. The tool targets the existing [Factory Analyzer item](https://steamcommunity.com/sharedfiles/filedetails/?id=3852842754). The upload contains the ZIP at the root and a separate preview image. Update the two existing gallery slots in order with [the resource trace](media/workshop/before.png) and [the snapshot comparison](media/workshop/after.png). Verify the QOL tag. Check the listing from a signed-out browser, subscribe on the test account and verify the installed ZIP against the GitHub checksum. On an isolated profile, run doctor, read the hacking group and compare a saved baseline after disconnecting one wire. [Valve's Workshop upload guide](https://partner.steamgames.com/doc/features/workshop/implementation)

## Community announcement draft

**What changed when I rewired my factory?**

I made a read-only mod that lets an MCP assistant inspect a running Upload Labs desktop. I saved my hacking setup, removed one wire, then asked what had changed. It pointed straight to the missing connection from Build Infection's Damage output to Spread Infection's DamageIn input. You can also trace a resource or check whether a node stayed idle during a sample.

[Watch the comparison](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/media/compare-rebuild.gif) · [Subscribe on Steam](https://steamcommunity.com/sharedfiles/filedetails/?id=3852842754) · [Install the companion](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/README.md#install-the-mcp-companion)

## Draft note for the author of Upload Labs MCP Bridge

Hi Pommes, I maintain the read-only [Upload Labs MCP companion](https://github.com/egor-fedorov/upload-labs-mcp). Its matching Workshop item is [Factory Analyzer](https://steamcommunity.com/sharedfiles/filedetails/?id=3852842754). Your setup instructions currently point players to our repository. Could you link the companion that supports your editing tools, or clarify which features work with our read-only server? That will help players install the matching pair. Thanks!

## First-week review

Seven days after launch, record Workshop views and current subscriptions, GitHub wheel downloads and installation issues. Count each channel separately. Repeat downloads, manual installs and existing subscribers make a cross-channel conversion rate unreliable. Group installation reports by platform and the stage printed by doctor.
