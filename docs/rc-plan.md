# First public release verification

The first public release pairs version 0.1.0 of the game mod with version 0.1.0 of the Python companion. The packaged tests and Steam/Proton rehearsals used the files identified below.

## Release artifacts

The 0.1.0 release uses package inputs from `c5d92b8`, including the corrections for doctor output on Windows code pages and Steam discovery through a symlinked Linux home. Two independent builds and the [verified Linux and Windows CI run](https://github.com/egor-fedorov/upload-labs-mcp/actions/runs/48065246648) produced the following SHA-256 values. The [release checklist](launch.md) covers publication and the subscribed-item rehearsal.

```text
4419ea56ca2732171c6150e21b183acf00c9550cb06520dbd0696e66b1e34ce7  EgorFedorov-UploadLabsMCP.zip
65035af5a4b40ec55bef2ced47cef87a828ecb7c26229e05ea124680ebcd0259  upload_labs_mcp-0.1.0-py3-none-any.whl
```

The installed wheel and ZIP passed 75 tests from outside the checkout on Linux with Python 3.14. The new cases exercise Flatpak and Snap behind a symlinked home, stale release references, and a mismatched ZIP or wheel during public Workshop staging. Both documented JSON client entries launched the pinned companion from a local wheel directory and listed its eleven tools over stdio. Ruff, ty (including Windows), the lockfile check and Twine's strict metadata check passed. The [candidate branch workflow](https://github.com/egor-fedorov/upload-labs-mcp/actions/workflows/release.yml?query=branch%3Arelease%2F0.1.0) repeats the packaged tests on three Linux Python versions and Windows.

On two separate copies of the reference Proton profile, Upload Labs 3.0.16 returned `ready` and captured 12 hacking nodes, 41 ports and 18 directed connections. The controlled run loaded the existing Workshop mods, verified the settings path shown in Preferences, and reopened the saved baseline in a fresh companion process. All seven resource rows replayed, and the comparison identified exactly one removed wire. A separate timing run of the same mod ZIP captured that group 20 times within the normal budget, with p95 game-thread collection of 3.11 ms. [Measurement setup and limits](performance.md)

The private Workshop item accepted the candidate mod ZIP and updated cover. The QOL tag and the two gallery slots were checked from the owner's client. The launch checklist reserves the public subscription test and the live PyPI OIDC exchange for release day. The Windows matrix exercises the packaged Godot fixture. A Windows Steam game session remains unverified.

## Earlier 0.1.0 candidate

On 2026-12-08 the artifacts built from `d003263` passed two independent builds with setuptools 84.2.1. Each of three clean environments installed the wheel and ran the suite from outside the checkout against the mod ZIP.

| Python | MCP SDK | Packaged tests |
| --- | --- | --- |
| 3.11.16 | 2.0.0 | 57 passed |
| 3.14.10 | 2.3.0 | 57 passed |
| 3.15.2 | 2.3.0 | 57 passed |

```text
0e423bf8dcabd7a6e9a374d8d89c7707d3dbd03f44e966a4ac75c9ea45d7ba00  EgorFedorov-UploadLabsMCP.zip
11761fe09f7e8c37e5815e297404c58e7a6f9545d7bf997e5543784457d3e5f2  upload_labs_mcp-0.1.0-py3-none-any.whl
```

With the game bridge disabled, stdio tests discovered all three packaged skills, fetched the exact bytes covered by the manifests, exercised the ordinary prompts and rejected unknown URIs. The Godot fixture verified a two-wire resource fork, repeated idle and shortage readings on a known recipe, and a removed connection after rewiring. The archive tests include duplicate names, Unicode search, prior JSON files, concurrent saves and incomplete listings.

The same files ran under the real loader on copies of the reference Proton profile for Upload Labs 3.0.16 (Steam build 26834449). Ordinary startup, controlled changes on a separate copy, and a controlled run with the profile's enabled Workshop mods all succeeded. The hacking selection contained 12 nodes, 41 ports and seven resource IDs. The resource map matched all 18 physical connections by endpoint and direction, including 16 internal and two outgoing wires. After restarting the stdio process, a case-insensitive search found the named baseline. Its seven resource rows replayed identically. Both controlled runs reported the one removed connection when comparing the imported baseline with the live desktop.

## Earlier verification

The verification matrix below records an earlier internal build numbered 0.6.0. It ran on Upload Labs 3.0.16, build 26834449, on CachyOS with Steam/Proton, Godot 4.7.2 and the game's bundled Godot Mod Loader 7.0.1.

## Starting point and completed stages

At baseline commit `ac62143`, the ZIP and wheel passed nine packaged-scene tests. The bridge had five live tools, category and group selection, selectable external neighbors, a detailed group read, bounded live pages, and in-game enable and port preferences. The Python process resolved the Proton settings file on every request. Pages sampled each visited node at a different time. The baseline had no post-tick contract, retained baselines, graph traversal, observations, evidence rules, offline replay or installation doctor.

| Stage | Dependency | Candidate evidence |
| --- | --- | --- |
| A. Tick boundary and data contract | Stock game research | Completed. The real timer's stock synchronous callback precedes the adapter. A deliberately mixed state was visible only to the in-tick control. Invalid scheduling, missing fields and incompatible adapters have distinct failures. |
| B. Capture and selection | A | Completed. Scope, neighboring summaries, frame membership, exact values, availability, IDs and scene generation share one immutable document. Localized reads reuse the existing graph logic. Normal requests have a cooperative frame budget; only explicit manual requests can extend it. |
| C. Indexed graph analysis | A–B | Completed. Tests exercise searches, both trace directions, path bounds, unknown internal routes, components, cycles, parallel edges, branch points and boundaries. Large and partial results include continuation or coverage. |
| D. History, diff and observation | B–C | Completed. The same baseline supports repeated analysis, explicit release, archive replay and comparison. Same-generation identity, changed scope, retired objects, missing measurements, quota and expiry are tested. Finite watches record gaps and clean up on cancellation, EOF and desktop change. |
| E. Diagnostics and economics | B–D | Completed for the rules in the game evidence guide. Labeled fixtures and a controlled real-game shortage verify the rule. A stock upgrade through its real button verifies the CPU candidate's price, currency and nominal effect. Unknown internal routes, unsupported inputs and uncovered opportunities remain visible in reports. |
| F. Connection and MCP contract | A, plus independent discovery work | Completed for the reference system. The doctor identifies installations, duplicate mods, effective settings, version skew and failed connection stage. Classic and modern stdio, structured and textual outputs, progress, cancellation and five original tools are covered. |
| G. Packaging, load and rehearsal | A–F | Both clean SDK test environments and the real-game rehearsals passed on the hashes below. The reference measurements and tested limits are recorded in the performance report. |

## Verification matrix

| Environment | Check and recorded outcome |
| --- | --- |
| Pure Python and replay | Deterministic findings, negative cases, missing evidence, directed graphs, compatibility, exact numbers, invalid archives, history quotas, gaps and concurrent starts. In-memory history and watches terminate with each stdio process. Valid explicit JSON archives reopen in a new process or with the bridge disabled. |
| Disposable Godot scene | The packaged mod handles ticking, paused/stopped timers, deferred listeners, port changes, deletion, reboot, new desktop, malformed third-party endpoints and groups. Huge repeated IDs are rejected before creating a full oversized JSON string. A smaller multimegabyte Unicode response succeeds. |
| Installed ZIP + wheel over stdio | 49/49 tests on Python 3.11.16 with SDK 2.0.0, and 49/49 on Python 3.14.10 with SDK 2.3.0. Commands ran from outside the source checkout. Wire tests cover 2025-03-26, 2025-11-25 and 2026-07-28, Unicode, progress, cancellation and orderly process exit. |
| Reproducible candidate | Two independent build trees per interpreter, then a cross-check on Python 3.11 and 3.14 using setuptools 84.2.1. ZIP and wheel SHA-256 matched across the runs. ZIP filenames and fixed metadata preserve loader paths. |
| Real game, ordinary boot | Unmodified packaged mod, real loader, fresh copy of the user's Proton profile, QA helper disabled. Both versions reported 0.6.0, status ready, schema 1. The strict hacking summary and live graph agreed on 12 selected nodes, 41 ports and 18 directed connections. |
| Real game, controlled fixture | A separate test-only mod registered three synchronous tick callbacks. The middle control observed a temporary mixed state. All five successive snapshots saw the completed state. A second capture after a disconnection produced a removed link. The watch recorded three distinct samples. The stock Process gate was closed with 0 available / 1 required. The CPU test lowered a maxed component on the copy, then bought the actual next level at the displayed price and checked the new clock. |
| Real game, Workshop coexistence | Repeated the tick, graph, watch, disconnection, process predicate and CPU purchase checks with `kuuk-SmartThreadManager` and `kuuk-SmartGPUManager` active through Godot Mod Loader. Captured the same group counts. |
| Load and responsiveness | Size/topology matrix, single and concurrent clients, slow TCP reader, repeated analysis, sampling, strict-capture refusals and legacy paged reads. A 1,000-node legacy traversal returned 156 pages, each within 16 KiB including the MCP envelope. [Methodology and results](performance.md) |
| Alternate environments | Off-host fixtures exercise multiple libraries, explicit prefixes, stale or duplicate installs, native and Flatpak paths. The actual native depot required a Steam license during the isolated download. A native game/loader rehearsal and a real Flatpak launch remain open. [Installation matrix](installation.md) |

The real-game runs used the installed Windows game binary and headless rendering on isolated writable copies. The game logged unavailable Steam stats/DLC services and unrelated missing stock autoload/ad resources in that environment. Candidate assertions cover the loaded desktop and its read path. Interactive rendering, Steam Cloud, achievements and DLC transactions have separate dependencies.

## Internal build evidence

The earlier 0.6.0 rehearsal used the following files built from commit `b9d655a`.

```text
531606d478b5c839b9e70cd5ee4a840dabfaa3d76195cc1627ee03c167350699  EgorFedorov-UploadLabsMCP.zip
a747c7a792c220e3951845b9a2f4673f396be171e44d054f43b8fe0a33fd3a01  upload_labs_mcp-0.6.0-py3-none-any.whl
```

## Verify the 0.1.0 candidate

With the pinned build backend installed, run the following from the checkout. Use a clean virtual environment for each SDK endpoint. The fixture tests need the `godot` executable on PATH. The loader rehearsal additionally requires a licensed local game, a populated Proton profile with a desktop, and the matching Proton runtime. Command-line overrides select nondefault locations.

```bash
python scripts/build_rc.py --out dist/rc-0.1.0
(cd dist/rc-0.1.0 && sha256sum --check SHA256SUMS)
root="$PWD"
qa="$(mktemp -d)"
python3.11 -m venv "$qa/venv"
"$qa/venv/bin/pip" install dist/rc-0.1.0/*.whl 'mcp==2.0.0'
(cd "$qa" && UPLOAD_LABS_TEST_MOD_ZIP="$root/dist/rc-0.1.0/EgorFedorov-UploadLabsMCP.zip" \
    "$qa/venv/bin/python" -m unittest discover -s "$root/tests" -v)
# Repeat with Python 3.14 and mcp==2.3.0 in a fresh directory.

export UPLOAD_LABS_TEST_MOD_ZIP="$PWD/dist/rc-0.1.0/EgorFedorov-UploadLabsMCP.zip"
"$qa/venv/bin/python" tests/benchmark_analytics.py --full
"$qa/venv/bin/python" tests/benchmark_pages.py
"$qa/venv/bin/python" scripts/real_game_smoke.py \
    --zip "$UPLOAD_LABS_TEST_MOD_ZIP" --server "$qa/venv/bin/upload-labs-mcp"
# Repeat with --probe, then with --probe --workshop for the controlled scenarios.
```

The harness copies the profile and uses a separate mod directory and ephemeral loopback port. Its temporary QA mod is built from test sources and excluded from the distributable mod. By default the temporary profile is removed when the command exits. `--evidence NEW_DIRECTORY` retains logs and a private copy of the save for local investigation. The controlled QA scenario expects a populated save with a hacking subsystem, a stock processing input and a processor with an available next level after fixture setup.

## Research and release boundary

Gameplay reads rely on a verified synchronous stock tick. A new game build needs the adapter probes, fixtures and real loader rehearsal before strict capture can be enabled. Custom node code with independent scheduling can require its own adapter. Expense rules for research, heat, internal conversion, measured throughput, binding capacity, surplus power and return on investment need verified units, formulas, observed demand and a before/after game oracle. The shipped CPU candidate reports the next nominal clock step and marks its effect on an observed constraint as unverified. [Game evidence and measurement semantics](game-adapter.md)

Any future command that rewires a node or buys an upgrade would need a separate capability, explicit player intent, validation of identities and funds at execution time, a preview, duplicate-request protection, and verification of the committed result. All shipped game operations read state. Verification is local to this candidate; publication in Steam Workshop or GitHub Releases is a separate action.
