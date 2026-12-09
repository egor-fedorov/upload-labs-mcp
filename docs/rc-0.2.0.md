# Factory Analyzer 0.2.0 candidate

The release unit is one Workshop ZIP for Upload Labs 3.0.16. It contains the game adapter, shared MCP and analysis code, Linux and Windows x86-64 Godot exports, their common pack and licenses. Python 0.1.0 remains the reference for tests and existing installations. No 0.2.0 wheel is required.

## Architecture and compatibility

| Entry point | Runtime | Available while the game is closed |
| --- | --- | --- |
| Streamable HTTP at the configured loopback port and /mcp | Upload Labs mod | No |
| Stdio and doctor via Prepare local client | Bundled native Godot export and PCK | Archive tools, help, skills, status and diagnostics |
| Existing upload-labs/1 TCP client | Existing companion and the same game port | Companion-specific |

The game adapter copies selected scene values at the verified stock post-tick signal. Native consumers resume on the next process update. Graph search, comparison and diagnostics operate on detached observations. Retained handles, continuations and watches belong to the serving process and client workspace. Keep the opaque URL copied by Preferences in the client configuration. Give each independent client a fresh copy. The plain /mcp URL shares one local history workspace. Releasing a handle leaves a saved archive on disk.

The bundled catalog comes from the locked reference implementation. Run `uv run python scripts/generate_native_contract.py --check` to verify its tool schemas, prompts, resource metadata, skill text and digests. Both native entry points load the same catalog and dispatcher.

## Acceptance record

| Gate | Required evidence |
| --- | --- |
| Pure logic | Compare all graph query modes, structural and numeric changes, findings, Unicode text and exact integer observations with the reference implementation. |
| Protocol and fixture | Exercise SDK discovery and legacy initialization, all eleven tools, byte-exact skill resources, named baselines, watches, session isolation and disable/rebind. |
| Artifact | Build twice from hash-verified stock templates and compare bytes. Verify unpack/install, checksums, clean stdout, doctor and offline replay on Windows and Linux. |
| In-game performance | Use the packaged mod and Godot Mod Loader on a copied Steam profile. In three warmed series, at least 19 of 20 hacking captures per series must fit the normal 4 ms cap. Exercise the 50 and 1,000 node topologies separately. |
| Native Windows Steam | Check the Workshop installation, settings panel, direct HTTP, native helper and uninstall in an actual Windows Steam installation. A Windows CI fixture covers the packaged client separately. |
| Publication | Review candidate results and outstanding platform checks before tagging or externally publishing the update. |

