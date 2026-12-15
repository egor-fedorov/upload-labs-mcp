# Factory Analyzer 0.3.1 verification

The Workshop ZIP contains the Godot mod, the shared MCP implementation and optional clients for Linux and Windows x86-64. The game adapter targets Upload Labs 3.0.16 with Godot Mod Loader 7.0.1.

## Release artifacts

```text
beb6b940cf757a55852450e83fc4de30c2232f7e050bdc64d64b5a1c5e954442  EgorFedorov-UploadLabsMCP.zip
21f4ab4b9b4c30087674a455d8d2e05cf1ec18debc0b424ce7fe26dd3def014a  docs/workshop-description.txt
d6b00a0f38c5db542f8aebbcd00a49e2dc445504e1c03d5ee8d171b392b18c9a  docs/workshop-notes/0.3.1.txt
8a4a9cad8b167d8bf260394cb204a949b30c6523ea5e2c4a7381f537ac9323ef  docs/media/workshop-cover.jpg
7309f2ea3b38b0b24f7d0266b35470802f06fa3e4d2905bc40b05eeaec51371a  docs/media/workshop/before.png
6002c234579a2a8daf0fc82dc8fbd976f94af4dfc812b0de6fffd165cab3310d  docs/media/workshop/after.png
524cf0b80a713a46d84d416d87988265b4d384f2f4f25be240741811b07a9d07  docs/media/workshop/tools.png
```

## Candidate checks on 2026-12-15

| Check | Result |
| --- | --- |
| Build | Two clean builds with managed Python 3.11.16, zlib 1.3.2 and verified Godot 4.7.2 templates produced identical ZIPs. All runtime sources matched their ZIP entries. |
| Tooling | The locked development environment needs no installed Python server. The contract check, Ruff and ty passed, including Windows type checking. |
| Analysis and archives | The native worker reproduced 179 frozen results on 48 inputs. The packaged client reopened a schema-1 archive, exported a copy and read it in a fresh process. |
| Transport | Tests covered all 11 closed argument schemas, legacy selectors, split headers, notification responses, disconnects during formatting and encoding, partial delivery, cancellation, worker refusal and history rollback. |
| Installation | A temporary installation switched from the published 0.3.0 ZIP to this build, back to 0.3.0 and forward again using one registration. Explicit cleanup retained both programs. Separate tests exercised damaged generations, locks and unrelated files. |
| Game | On CachyOS under Proton, the real loader mounted the candidate in a disposable Workshop tree. The hacking selection contained 12 nodes, one external neighbor, 41 ports and 18 wires across seven resources. A controlled disconnect appeared in the diff. The prepared client reported ready and later replayed all seven resource rows offline. |
| Size and latency | The 1,000-node stdio traversal used 190 pages with a largest response of 16,235 bytes. The overlapping 5,000-node desktop exceeded the full capture budget. Both local one-node queries succeeded. These are observations from one run. |

## Release gates and limits

The [release procedure](launch.md) requires successful PR, main and tag jobs, matching hashes for the tested and published ZIP, then a check of the actual Workshop subscription and change note. This record describes the pre-publication tests.

Windows CI checks the packaged executable and inherited pipes. Live Windows Steam play, native Linux game delivery, sandboxed Steam installations and a first-time subscription on a clean machine require separate verification.

## Reproduce

Use the [development setup](../CONTRIBUTING.md) and [packaging instructions](installation.md). Set `UPLOAD_LABS_TEST_MOD_ZIP` to the built ZIP for the full suite. The benchmark entry points are `tests/benchmark_pages.py`, `tests/benchmark_analytics.py --quick` and `tests/benchmark_native.py --zip ZIP`. The real-game check uses `scripts/real_game_smoke.py --zip ZIP --native-http --probe` with a disposable copy of a populated Steam/Proton profile.
