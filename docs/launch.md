# Publishing Upload Labs MCP

Release notes and the two download URLs refer to the same three-part version. Push the candidate to a `release/*` branch to run the platform matrix before review. After the audit, confirm the changelog date. After testing the packaged files on Windows, Linux and a disposable Proton profile, push the matching tag. Compare the draft’s ZIP and wheel hashes to the real-game test pair and publish the GitHub Release.

For Steam, download those assets and their checksum file into a fresh directory. Run the staging tool from the matching tag. The default prepares a private item update. For a live item, use `--public` to keep it visible.

```sh
python scripts/stage_workshop.py --pair dist/rc --out dist/workshop-0.1.0 --public
```

From an authenticated SteamCMD session, run `workshop_build_item` with the absolute path to the printed VDF. The tool targets the existing [Factory Analyzer item](https://steamcommunity.com/sharedfiles/filedetails/?id=3852842754). The upload contains the ZIP at the root and a separate preview image. Keep the two gameplay screenshots in the item's gallery. Check the listing from a signed-out browser, subscribe on the test account and verify the installed ZIP against the GitHub checksum. On an isolated profile, run doctor, read the hacking group and compare a saved baseline after disconnecting one wire. [Valve's Workshop upload guide](https://partner.steamgames.com/doc/features/workshop/implementation)

## Community announcement draft

**What changed when I rewired my factory?**

I made a read-only mod that lets an MCP assistant inspect a running Upload Labs desktop. I saved my hacking setup, removed one wire, then asked what had changed. It pointed straight to the missing connection from Build Infection's Damage output to Spread Infection's DamageIn input. You can also trace a resource or check whether a node stayed idle during a sample.

[Watch the comparison](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/media/compare-rebuild.gif) · [Subscribe on Steam](https://steamcommunity.com/sharedfiles/filedetails/?id=3852842754) · [Install the companion](https://github.com/egor-fedorov/upload-labs-mcp#install-the-mcp-companion)

## First-week review

Seven days after launch, record Workshop views and current subscriptions, GitHub wheel downloads and installation issues. Count each channel separately. Repeat downloads, manual installs and existing subscribers make a cross-channel conversion rate unreliable. Group installation reports by platform and the stage printed by doctor.
