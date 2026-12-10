# Publishing Factory Analyzer

## Prepare a 0.2.0 candidate

1. Build on a release branch with the pinned export templates. Run `uv run --managed-python --python 3.11.16 --no-project python scripts/build_rc.py --templates /path/to/templates --out dist/rc-0.2.0`. Keep the ZIP and SHA256SUMS from the same build.
2. Run the tests on the extracted release artifact. Read the native Linux and Windows reports, copied Steam/Proton profile test and the measurements in the candidate record. A clean native Windows Steam installation is a separate manual check. [Verification gates](rc-0.2.0.md)
3. Check Workshop copy, media and versioned links against the candidate commit. Write player-facing changes and upgrade instructions in `docs/workshop-notes/<version>.txt`. The staging script reads the file matching the ZIP version for Steam’s **Change Notes** tab. [0.2.0 change notes](workshop-notes/0.2.0.txt)
   Ask the maintainer to audit the candidate and approve publication.
4. After approval, check the `Unreleased` entries against the changes since the previous tag. Move the shipped entries under `## <version> — YYYY-MM-DD` in `CHANGELOG.md` and leave pending work under `Unreleased`. Record the verified artifact checksum. Rebuild and recheck if a packaged file changes.

## Publish the reviewed ZIP

1. Tag the reviewed commit. The workflow takes the GitHub Release description from that version’s changelog section at the tag. Let the tag build complete on Linux and Windows and compare the draft’s ZIP and SHA256SUMS with the reviewed files.
2. Publish the GitHub Release with the title `Upload Labs MCP <version>` (for example, `Upload Labs MCP 0.2.0` for tag `v0.2.0`) and fast-forward the default branch. Confirm the tagged installation instructions open.
3. Download the released assets into a fresh directory. Stage the Workshop item from that directory using the matching tag's `scripts/stage_workshop.py`. Inspect its item ID, content folder, version, visibility and change note before submitting.
4. Upload the staged file to the existing Workshop item. In the item's gallery editor, add [the 0.2.0 tool card](media/workshop/tools.png) after the two rebuild screenshots. SteamCMD's `previewfile` sets the cover. The gallery uses separate image slots. Verify the three images, the change note and a clean subscription.

The 0.2.0 build produces a single player ZIP. The PyPI publisher remains available for the historical Python version. Its 0.1.0 runbook and release hashes are preserved in the release tag. [0.1.0 release record](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/launch.md)
