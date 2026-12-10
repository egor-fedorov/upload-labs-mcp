# Factory Analyzer 0.2.0 release verification

The release unit is one Workshop ZIP for Upload Labs 3.0.16. It contains the game adapter, shared MCP and analysis code, Linux and Windows x86-64 Godot exports, a bootstrap pack, a shared program pack and license notices. Python 0.1.0 remains the reference for tests and existing installations.

## Release artifacts

```text
2d211a8eb8053e2a37300c44beff0c90ea9c94441f296a3963d29f8f773178be  EgorFedorov-UploadLabsMCP.zip
```

## Architecture and compatibility

| Entry point | Runtime | Available while the game is closed |
| --- | --- | --- |
| Streamable HTTP at the configured loopback port and /mcp | Upload Labs mod | No |
| Stdio and doctor via Prepare local client | Bundled native Godot export and PCK | Archive tools, help, skills, status and diagnostics |
| Existing upload-labs/1 TCP client | Existing companion and the same game port | Companion-specific |

The game adapter copies selected scene values at the verified stock post-tick signal. Native consumers resume on the next process update. Graph search, comparison and diagnostics operate on detached observations. Retained handles, continuations and watches belong to the serving process and client workspace. Keep the opaque URL copied by Preferences in the client configuration. Give each independent client a fresh copy. The plain /mcp URL shares one local history workspace. Releasing a handle leaves a saved archive on disk.

The bundled catalog comes from the locked reference implementation. Run `uv run python scripts/generate_native_contract.py --check` to verify its tool schemas, prompts, resource metadata, skill text and digests. Both native entry points load the same catalog and dispatcher.

## Acceptance record

Checks on 2026-12-10 used the candidate ZIP above, Godot 4.7.2 and Upload Labs 3.0.16. [Packaged source](https://github.com/egor-fedorov/upload-labs-mcp/commit/1a899eb) · [Linux and Windows CI](https://github.com/egor-fedorov/upload-labs-mcp/actions/workflows/release.yml)

| Gate | Result |
| --- | --- |
| Analysis parity | The native analyzer matches the Python reference on 168 cases across 36 input documents, including bounded traversals, comparisons, diagnostics, Unicode and exact integers. |
| Protocol and fixture | The local Linux suite passed all 97 tests. The CI matrix covers Linux with Python 3.11, 3.14 and 3.15 and Windows with Python 3.14. The SDK exercises both transports, eleven tools, byte-exact skill resources, named baselines, watches, session isolation and disable/rebind. A cancelled HTTP waiter leaves the other HTTP and TCP waiters on the same captured tick. A deferred tick writer must reject both normal and extended captures. |
| Artifact | Two clean local builds yielded the same 66,676,375-byte ZIP. GitHub Actions attaches the ZIP and its checksum to the build run for independent comparison. Test fixtures install the helper, keep its pipes open across requests, exercise update and rollback using the original registration, replay archived state and verify shutdown at EOF. |
| Copied Steam/Proton profile | Godot Mod Loader loaded the candidate as the only copy of the mod. Direct MCP returned 12 hacking nodes, one external neighbor, 41 ports and 18 wires. The comparison identified the exact disconnected wire. The actual Preferences button prepared the Linux helper in the Proton profile, and its doctor returned `ready`. After the game exited, the helper reported `offline` and reproduced all seven archived resource rows over stdio. |
| Capture budget | All three warmed batches passed the minimum of 19 successful calls out of 20. Each batch returned 20/20 detailed snapshots within 4 ms. Collection p95 was 3.134, 2.916 and 3.101 ms. [Benchmarks and reproduction](performance.md) |
| Native Windows Steam | Open. The Windows runner tests the packaged client and a synthetic desktop. A Windows Steam gameplay session requires a tester with the game installed. |
| Release approval | The maintainer approved publication on 2026-12-10. The checksum above identifies the approved ZIP. |

## Windows Steam acceptance

1. On a Windows x86-64 Steam installation of Upload Labs 3.0.16, activate a single copy of the candidate ZIP. Record its checksum and the game's Mod Loader success entry. Open a disposable copy of a desktop.
2. Enable the server in Preferences, copy its MCP URL into a client, and verify that `get_status` returns `ready`. Capture a populated category and save a named baseline.
3. Choose **Prepare local client** and register the copied stdio configuration. Run the copied doctor command. Check that the selected profile, port and versions match the game.
4. Close the game. Restart the stdio client and open the saved baseline. Confirm the same node and connection counts. Disable or remove the test copy and verify that the game still loads the desktop.
