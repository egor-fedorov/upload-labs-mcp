# Factory Analyzer 0.3.0 candidate verification

This candidate targets Upload Labs 3.0.16 and Godot Mod Loader 7.0.1. The single ZIP contains the mod, shared native analysis code, local Linux and Windows x86-64 clients, and their licenses. The public release remains separate from this candidate.

## Release artifacts

```text
58691dd2014a5323a67e8fd72378481127f2809b4fbec45aa3d97cb1939341be  EgorFedorov-UploadLabsMCP.zip
a04b3c16ed8e7dc1db729c3c2cae81cf3f65a17d7ef70221d377c2baaf65fdc3  docs/workshop-description.txt
2fcc85d75cf9a0722f5c71d45f441c68a0a6416715576c8e2754cc0169aed079  docs/workshop-notes/0.3.0.txt
8a4a9cad8b167d8bf260394cb204a949b30c6523ea5e2c4a7381f537ac9323ef  docs/media/workshop-cover.jpg
7309f2ea3b38b0b24f7d0266b35470802f06fa3e4d2905bc40b05eeaec51371a  docs/media/workshop/before.png
6002c234579a2a8daf0fc82dc8fbd976f94af4dfc812b0de6fffd165cab3310d  docs/media/workshop/after.png
524cf0b80a713a46d84d416d87988265b4d384f2f4f25be240741811b07a9d07  docs/media/workshop/tools.png
```

## Verification on 2026-12-12

| Environment | Result |
| --- | --- |
| Local build | Two clean builds produced identical ZIPs with managed Python 3.11.16, zlib 1.3.2 and verified Godot 4.7.2 template members. |
| Packaged tests | All 114 local tests passed with the candidate ZIP selected. The contract generator, uv lock check, Ruff and ty checks passed, including the Windows target. |
| Synthetic desktop and native stdio | Reproduced the final gap over HTTP and stdio. A stalled one-second watch returned one sample and three missed slots. The 60-second HTTP run returned 28 samples and two missed slots. Read and diagnosis reported incomplete coverage. |
| Graph and history | Checked 480 reference path queries and 15 synthetic graphs. Damaged detailed wires failed at ingestion. The mixed counter delta was −1. A local connection disappearance with unchanged desktop wiring was flagged as visibility limited. A reboot invalidated a live cursor on the same window container. |
| MCP and settings | Verified supported revisions, split Accept, fixed-length policy, modern and legacy error codes, cancellation, private settings errors, category selection and integer defaults over the two transports. |
| Steam/Proton on CachyOS | The real Mod Loader mounted the candidate in a disposable copy of the game and profile. The hacking selection contained 12 nodes, one external neighbor, 41 ports and 18 classified wires across seven resources. A scripted disconnect changed the comparison. The prepared client reported ready and read all seven resource rows offline. [Timing and budget misses](performance.md) |
| Workshop rehearsal | Local staging verified the description, notes and gallery against the checksums above. The staged VDF preserved the reviewed text and existing item ID. The versioned URLs target a future tag. No live update is part of candidate preparation. |

## Remaining release gates

- Check the merged main workflow and its ZIP hash using [the release procedure](launch.md). Require all supported CI jobs and repeat on the exact tag.
- Real Windows Steam play, native Linux game delivery, Flatpak and Snap gameplay, graphical clipboard behavior and a clean Workshop subscription remain separate manual checks. Windows CI exercises native pipes and packaged files. The Proton smoke uses copied game files and a disposable Workshop tree.
- Verify the live gallery and change note after an approved publication. No public tag or Steam delivery is implied by these results.

## Reproduce

Follow [the build and packaged test instructions](installation.md) and [performance commands](performance.md). Regression tests in `tests/native_state.gd`, `tests/test_native_protocol.py`, `tests/test_native_mcp.py`, `tests/test_validation.py` and `tests/test_history.py` cover deadlines, transport boundaries, connection evidence and reference lifetimes.
