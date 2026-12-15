# Publishing Factory Analyzer

## Review the candidate

1. Prepare one ZIP for the in-game server and both native clients. On the candidate branch, run `uv run --managed-python --python 3.11.16 --no-project python scripts/build_rc.py --templates /path/to/templates --out dist/candidate-0.3.1`. Use a fresh destination for each release.
2. Run the tests on that ZIP and the real-game check on a copy of the profile. Record the ZIP hash and the hashes of the description, notes, cover and gallery in [the candidate record](rc-0.3.1.md). Distinguish Windows runner tests from a real Windows Steam session. [Measurements](performance.md)
3. Check all eleven tools against the [gallery](media/README.md), review [the description](workshop-description.txt) and [the Steam change note](workshop-notes/0.3.1.txt). Review scripts locally with `python scripts/stage_workshop.py --release dist/candidate-0.3.1 --out dist/local-review`. This creates a private VDF. Never upload that rehearsal file to a public item.
4. After publication approval, move only shipped entries from `Unreleased` to a dated `## 0.3.1 — YYYY-MM-DD` heading in CHANGELOG.md. Check that all versioned Workshop links will resolve at the tag. Run `python scripts/release_notes.py v0.3.1 dist/release-notes.md` and review the result. Changes to package inputs require a new build, validation and checksum. Changes to Workshop files require renewed review and new checksums.

## Merge before tagging

1. Submit final release changes through a pull request against protected `main`. Wait for the build and all Linux and Windows jobs. Merge through GitHub. Auto-deletion of the source branch is expected.
2. Record the merged commit from the PR, fetch `origin/main` and check out that exact SHA. Confirm it is the intended release commit on main. Wait for the **push to main** workflow for the same SHA. Download its `upload-labs-mcp` artifact into an empty directory with `gh run download RUN_ID -n upload-labs-mcp -D dist/merged`. Check SHA256SUMS and compare the ZIP to the reviewed hash. Stop if anything differs.
3. Tag that exact commit with `git tag -a v0.3.1 MERGE_SHA -m "Upload Labs MCP 0.3.1"` and push only that tag. Confirm the remote tag resolves to the recorded SHA. The tag workflow verifies the manifest, candidate hash, packaged tests and changelog section. A rerun refreshes a draft only. It refuses to overwrite a published release.
4. Compare the draft’s ZIP and SHA256SUMS against the reviewed artifact. Check the title `Upload Labs MCP 0.3.1`, changelog text and tagged documentation. Publish the approved GitHub Release. Confirm the latest download and all Workshop links resolve before touching Steam.

## Update the existing Workshop item

1. Download the published assets into a **new** directory with `gh release download v0.3.1 -D dist/published-0.3.1`. From the matching tag run `python scripts/stage_workshop.py --release dist/published-0.3.1 --out dist/steam-0.3.1 --public`. This only writes local files. Inspect app 3606890, item 3852842754, visibility 0, the sole ZIP, title, description, cover and change note.
2. Use SteamCMD with the reviewed VDF or the signed-in owner's Steamworks item update. Keep the existing cover and three gallery previews when their checksums match. For changed media, update the cover and preserve the gallery order of before, after and tools. Compare source hashes with the candidate record before upload.
3. Check the live page and Change Notes in a signed-out view. Compare the rendered text, code snippets, destinations and image order against the staged inputs. Compare original assets by hash when available. Steam may recompress images, so also inspect the displayed results. Verify a clean subscription, one successful loader entry and the delivered ZIP digest. Record any remaining delivery or platform checks explicitly.

The historical [Python 0.1.0 release record](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/launch.md) covers the separate PyPI workflow. The native release has no wheel.
