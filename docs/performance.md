# Capture and analysis performance

## Native MCP 0.3.0 candidate

On 2026-12-12 the candidate ZIP ran on a copied Upload Labs 3.0.16 desktop under Proton on CachyOS. The hacking category had 12 selected nodes, one external neighbor, 41 ports and 18 wires. Of 60 normal-budget attempts, 53 succeeded and seven returned `capture_budget_exceeded`. Times below describe successful calls only. These are measurements from one machine and save. They do not establish a performance guarantee.

| Batch | Accepted | Collection p50 / p95 (ms) | SDK over HTTP p50 / p95 (ms) |
| --- | ---: | ---: | ---: |
| 1 | 17/20 | 2.991 / 3.950 | 75.286 / 82.692 |
| 2 | 18/20 | 2.970 / 3.752 | 70.977 / 82.912 |
| 3 | 18/20 | 2.825 / 3.522 | 74.290 / 77.245 |

The headless Godot 4.7.2 benchmark used the same ZIP. Each row represents one detailed extended-budget capture. Retained summary time is the median of repeated queries. Topology time includes every display page. On 1,000 nodes, the 500-node traversal limit intentionally produces a partial result.

| Graph | Nodes | Ports | Collection (ms) | Capture HTTP (ms) | Retained summary (ms) | Topology (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Chain | 50 | 100 | 3.423 | 133.029 | 41.657 | 42.641 |
| Chain | 1,000 | 2,000 | 58.608 | 478.144 | 42.214 | 49.388 |
| Ring | 50 | 200 | 5.918 | 70.389 | 47.503 | 89.639 |
| Ring | 1,000 | 4,000 | 83.512 | 869.913 | 41.535 | 188.981 |
| Hub | 50 | 51 | 3.363 | 63.899 | 42.969 | 44.121 |
| Hub | 1,000 | 1,001 | 28.742 | 292.191 | 44.770 | 55.146 |

A separate 200-node ring with a detailed extended capture took 14.255 ms to collect and 193.944 ms over HTTP. A raw bridge read of that topology serialized 343,730 bytes in 43.165 ms. In a separate 1,000-node ring run, one-node requests succeeded 20/20 times from one client and 40/40 times from two concurrent clients. Median end-to-end times were 72.206 ms and 82.262 ms respectively. With a local watch active, all 20 one-node requests succeeded. Whole-ring reads exceeded the normal budget 20/20 times. A three-slot full-ring watch correctly returned zero samples, three gaps and incomplete coverage.

Prefer a small scope for sampling. For an expensive manual read, request one extended capture and reuse the resulting ID. Background sampling always keeps the normal frame budget.

```sh
uv run --locked python tests/benchmark_native.py --zip dist/candidate-0.3.0/EgorFedorov-UploadLabsMCP.zip
uv run --locked python scripts/real_game_smoke.py --zip dist/candidate-0.3.0/EgorFedorov-UploadLabsMCP.zip --native-http --probe --measure-hacking
```

## Native MCP in 0.2.0

On 2026-12-10, the packaged mod ran in Upload Labs 3.0.16 under Proton on CachyOS. A copied desktop supplied 12 hacking nodes, one external neighbor, 41 ports and 18 connections. Three warm-up calls preceded three batches of 20 detailed snapshots. All 60 succeeded with the normal 4 ms capture budget. Each successful call includes the synchronous timer and tick listener checks in its collection time. HTTP latency also includes waiting for a tick and delivering the handle. [Tested ZIP and platform checks](rc-0.2.0.md)

| Batch | Accepted | Collection p50 / p95 (ms) | SDK over HTTP p50 / p95 (ms) |
| --- | ---: | ---: | ---: |
| 1 | 20/20 | 2.836 / 3.134 | 69.115 / 76.206 |
| 2 | 20/20 | 2.741 / 2.916 | 72.445 / 75.966 |
| 3 | 20/20 | 2.773 / 3.101 | 72.480 / 76.108 |

The synthetic benchmark used the same ZIP in headless Godot 4.7.2. Each row measures one full, detailed capture with the explicit extended budget. The last column is the median of five summaries using the same snapshot handle. The 1,000-node topology queries explicitly reported the 500-node traversal limit.

| Graph | Nodes | Ports | Wires | Collection (ms) | Capture over HTTP (ms) | Retained summary over HTTP (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Chain | 50 | 100 | 49 | 2.18 | 141.87 | 41.35 |
| Chain | 1,000 | 2,000 | 999 | 46.13 | 413.29 | 41.40 |
| Ring | 50 | 200 | 100 | 3.72 | 103.76 | 41.42 |
| Ring | 1,000 | 4,000 | 2,000 | 77.16 | 797.58 | 41.41 |
| Hub | 50 | 51 | 49 | 1.43 | 58.66 | 41.41 |
| Hub | 1,000 | 1,001 | 999 | 24.50 | 252.96 | 41.25 |

To reproduce on a development machine, build the candidate using the pinned export templates. The second command needs the installed Steam game, Proton and a save containing the hacking category. It creates a disposable profile for the test. [Build instructions](installation.md#build-a-candidate)

```sh
uv run --locked python tests/benchmark_native.py --zip dist/rc-0.2.0/EgorFedorov-UploadLabsMCP.zip
uv run --locked python scripts/real_game_smoke.py --zip dist/rc-0.2.0/EgorFedorov-UploadLabsMCP.zip --native-http --probe --measure-hacking
```

## Historical Python companion measurements (0.1.0)

Run on a machine with headless Godot 4.7.2 on `PATH`. From a checkout of the v0.1.0 tag, build the release pair and install its wheel in a fresh environment. The example uses a temporary Linux environment and the same SDK version as the reference run.

```bash
python scripts/build_rc.py --out dist/rc-0.1.0
python -m venv /tmp/upload-labs-benchmark
/tmp/upload-labs-benchmark/bin/pip install dist/rc-0.1.0/upload_labs_mcp-*.whl 'mcp==2.3.0'
export UPLOAD_LABS_TEST_MOD_ZIP="$PWD/dist/rc-0.1.0/EgorFedorov-UploadLabsMCP.zip"
/tmp/upload-labs-benchmark/bin/python tests/benchmark_analytics.py --full
/tmp/upload-labs-benchmark/bin/python tests/benchmark_pages.py
```

`--quick` runs four representative shape/size pairs in CI. `--full` runs all sixteen. Both also exercise a category selection on 1,000 windows with 20 and 80 group frames. Use `--frames` on its own to compare the latter cases against an older ZIP that may refuse an extended capture. Each row is a JSON object so repeated runs can be compared on the same host. The fixture creates a linear chain, a ring with two outgoing connections per node, a hub serving every other node, and the same ring inside overlapping frame selections. The fixture uses the packaged bridge with a synthetic simulation timer. Release smoke tests exercise the real game and loader separately.

## What is timed

- **Collection** measures the game thread copying the selected state into plain values at the tick barrier. The default cooperative budget is 4 ms and the opt-in extended budget is 250 ms, with at most 65,536 work units. Requests that reach a limit return an explicit error. A single Godot operation or scheduler delay can overshoot a cooperative deadline.
- **Encoding and transport** use an independent extended-budget TCP request. Successful responses include collection time and worker time for size checks and JSON serialization. The probe records exact reply bytes, time to the first byte, and time from the first byte to the newline. Time to first byte includes tick alignment, copying, worker scheduling and serialization. Read-tail time includes client scheduling and the bridge's per-frame writes.
- **End-to-end MCP latency** runs another capture through stdio in the installed Python package, including bridge round trip, validation, retention and a compact snapshot handle. The probe checks the complete JSON-RPC response size, including its envelope and newline, against 16 KiB. Large snapshots stay behind a handle and have a separate 8 MiB data limit. The wide TCP and MCP samples use different ticks.
- **Local query latency** uses one selected node on the same desktop. Two concurrent stdio clients request the same selection and receive their own handles. The retained-graph measurement reports the first summary and the median of the next five calls on one handle.
- **Active-frame p95** brackets the actual bridge capture callback on ticks with queued work. The probe submits twenty rounds of distinct one-node requests for each reader count. It measures the tick handling the request whether the copy succeeds or reaches its budget. The sample excludes unrelated frames, rendering and asynchronous serialization.
- **Sampling and backpressure** measure a three-sample watch at 250 ms intervals on a warm Python process and an independent status request while a TCP reader leaves a large reply undrained. The watch reports sample gaps and the observed change in Linux resident memory. Allocator reuse and polling affect RSS. It does not measure isolated per-snapshot heap use.

The legacy page benchmark records p95 first-page and continuation work for one and two readers and checks the byte limit across its older, live graph interface. [Analytical capture probe](../tests/benchmark_analytics.py) · [Legacy page probe](../tests/benchmark_pages.py)

## 0.1.0 category selection with many groups

The audit ZIP (`0e423bf8dcab`) and revised ZIP (`4419ea56ca27`) ran on the same CachyOS host with headless Godot 4.7.2. The benchmark selected 12 hacking nodes on a 1,000-window ring with four external neighbors and 27 incident links. For each successful capture it checked the nodes and wires against the live graph and the group memberships against the stock frames. Times below measure active game-thread capture callbacks, including callbacks that returned a refusal. Each cell covers 20 requests.

| Frames | Budget | Before, successful | Before p50 / p95 (ms) | After, successful | After p50 / p95 (ms) |
|---:|---|---:|---:|---:|---:|
| 20 | Normal | 0/20 | 5.45 / 6.89 | 3/20 | 4.14 / 4.21 |
| 20 | Extended | 20/20 | 21.26 / 24.79 | 20/20 | 10.57 / 10.76 |
| 80 | Normal | 0/20 | 5.66 / 7.01 | 0/20 | 4.18 / 4.22 |
| 80 | Extended | 0/20 | 32.62 / 43.24 | 20/20 | 11.41 / 14.60 |

A separate instrumented run counted calls to `Rect2.encloses`. With 20 frames the audit implementation performed 20,000 tests and the revised algorithm performed 240. With 80 frames the audit implementation performed 59,000 tests before hitting its work-unit limit. The revised implementation completed the same selection in 960 tests. The timing runs used the uninstrumented ZIPs. Use one explicit extended capture and reuse its snapshot ID if normal capture reports `capture_budget_exceeded`. Background sampling always uses the normal budget.

The same ZIPs ran against a copy of a real Upload Labs 3.0.16 Proton save. The selected hacking subsystem contained 12 nodes, 41 observed ports and 18 incident connections. Each budget completed 20 of 20 requests on both builds. Normal collection p50 / p95 changed from 3.346 / 3.405 ms to 2.849 / 3.111 ms. Extended collection changed from 3.357 / 3.449 ms to 2.856 / 3.058 ms. These timings use the successful capture's game-thread `capture_us`. They exclude alignment to the next tick, encoding and transport. To repeat on a test save, add `--measure-hacking` to the [real-game smoke command](../scripts/real_game_smoke.py).

## Historical full-matrix reference run

The full matrix ran on CachyOS x86-64, Intel Core i5-12400F, headless Godot 4.7.2, Python 3.14 and MCP SDK 2.3.0. The internal development build used for these measurements was numbered 0.6.0 and had SHA-256 prefixes `531606d478b5` (ZIP) and `a747c7a792c2` (wheel). Raw and MCP captures are independent single samples per cell. Repeated timing is identified in the tables.

### Extended detailed selection

All times are in milliseconds. “First byte” and “Read tail” describe the raw TCP reply. “MCP wall” is the end-to-end stdio capture. A budget refusal in both captures is marked **limit**. For those rows, the wire size and wall times describe delivery of the error.

| Topology | Nodes | Collection | Encoding | TCP KiB | First byte | Read tail | MCP wall |
|---|---:|---:|---:|---:|---:|---:|---:|
| Chain | 50 | 5.49 | 9.43 | 44.4 | 34.22 | 0.03 | 66.61 |
| Chain | 200 | 22.60 | 22.33 | 176.9 | 101.31 | 0.13 | 118.20 |
| Chain | 1,000 | 49.83 | 112.72 | 885.7 | 196.80 | 16.88 | 298.00 |
| Chain | 5,000 | 209.98 | 760.40 | 4,447.4 | 1028.13 | 112.19 | 1531.14 |
| Ring | 50 | 9.15 | 13.00 | 84.1 | 54.84 | 0.02 | 70.55 |
| Ring | 200 | 28.56 | 42.83 | 335.7 | 115.37 | 5.38 | 111.80 |
| Ring | 1,000 | 73.83 | 361.81 | 1,678.6 | 488.78 | 36.02 | 694.76 |
| Ring | 5,000 | **limit** | — | 0.1 | 331.67 | 0.01 | 323.66 |
| Hub | 50 | 2.70 | 5.71 | 30.2 | 23.51 | 0.02 | 68.62 |
| Hub | 200 | 16.46 | 21.94 | 119.0 | 52.92 | 0.02 | 107.15 |
| Hub | 1,000 | 35.40 | 72.43 | 593.2 | 154.24 | 11.28 | 227.63 |
| Hub | 5,000 | 130.66 | 551.26 | 2,968.2 | 740.61 | 67.61 | 1035.43 |
| Overlap | 50 | 5.54 | 11.93 | 86.6 | 41.23 | 0.02 | 62.64 |
| Overlap | 200 | 28.11 | 42.50 | 343.4 | 109.94 | 5.40 | 105.99 |
| Overlap | 1,000 | 75.49 | 362.67 | 1,712.4 | 468.91 | 33.75 | 703.30 |
| Overlap | 5,000 | **limit** | — | 0.1 | 333.57 | 0.01 | 336.26 |

### Local requests and observation

All sixteen configurations served a one-node selection for both reader counts, including the two 5,000-node desktops that refused an extended detailed capture. Across the matrix, the one-client batch took 16.61–68.05 ms. The two-client batch took 48.01–58.28 ms. Median retained summary times per configuration ranged from 1.63 to 3.23 ms. The largest extended-capture handle response used 1,365 stdio bytes and the largest one-node capture response used 1,318 bytes.

The normal-mode acceptance target on this host was an active-frame p95 below 8 ms on a 1,000-node graph with one or two readers. The two-reader probe used different node selections, exercising admission across ticks. The table shows measured p95 in milliseconds and successful request counts.

| Topology | One reader | Successful | Two readers | Successful |
|---|---:|---:|---:|---:|
| Ring | 1.278 | 20/20 | 1.281 | 40/40 |
| Hub | 0.747 | 20/20 | 0.738 | 40/40 |
| Overlap | 1.091 | 20/20 | 1.086 | 40/40 |

Both finite watches collected three samples and terminated at the sample limit, with zero missed samples. The chain watch used 8,528 bytes for its final read and showed a +16 KiB RSS change. The ring watch used 12,788 bytes and showed +16 KiB. On the 1,000-node hub, an independent status request completed in 7.96 ms while another TCP reader held a large response open.

### Legacy live pages

The same ZIP and wheel also ran the original live-page benchmark with the oldest supported SDK, 2.0.0, on the same host. Values are p95 main-thread milliseconds. The 1,000-node ring had 2,000 connections. A complete traversal over MCP used 156 pages and reached a maximum of 16,235 wire bytes on one page.

| Nodes | Whole live graph bytes | Whole live graph ms | One reader first / continuation | Two readers first / continuation |
|---:|---:|---:|---:|---:|
| 200 | 201,856 | 23.03 | 1.35 / 1.16 | 2.74 / 2.40 |
| 1,000 | 1,017,555 | 121.81 | 1.97 / 1.16 | 3.91 / 2.29 |

The wide-ring results show where narrowing the scope matters. Select a node or short radius for normal play, reuse the snapshot ID for successive analyses, and use an explicit extended capture when a one-frame delay is acceptable. Hardware, scheduler load, modded frame membership code and game-wide tick work affect the available frame time.
