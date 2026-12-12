# Workshop gallery

## Rebuild comparison

The Workshop gallery shows two questions an assistant can answer on a real Upload Labs 3.0.16 save. The first traces the red wire between two hacking nodes. The second compares the saved baseline with the desktop after the player disconnects it. The yellow rings mark the same ports in both frames.

| Before | After |
| --- | --- |
| [![Where does Infection Damage go?](workshop/before.png)](workshop/before.png) | [![What changed after I rewired? One wire was removed.](workshop/after.png)](workshop/after.png) |

The `Before rebuild` baseline covers 12 selected hacking nodes, 41 observed ports and 18 connections. The comparison identified one removed `infection_damage` connection, from `Build Infection / Damage` to `Spread Infection / DamageIn`. The JSON joins the comparison’s endpoint IDs with the node and port labels from the same desktop. [Captured record](change.json) · [Original before frame](before.png) · [Original after frame](after.png) · [Animated comparison](compare-rebuild.gif)

## Factory Analyzer tool card

[![Factory Analyzer’s 11 tools for inspecting a desktop, tracing resources and tracking changes. The live server runs inside Godot and accepts local HTTP connections.](workshop/tools.png)](workshop/tools.png)

The third gallery image lists all 11 MCP tools. Each bullet names a tool, with selected arguments on the line below. A trailing `?` marks an optional input, and `{}` means the tool takes no arguments. The example selects hacking nodes because `get_graph` requires a category or group when requesting ports. [Tool reference and worked examples](../analysis.md#mcp-tool-index)

The [gallery layout](workshop/gallery.html) has three slides. To reproduce their PNGs, open `#before`, `#after` or `#tools` in Chromium with Fira Sans and DejaVu Sans Mono installed. Capture the viewport at 1440 × 810, device scale factor 1 and 100% zoom.

## Reproduce the original 0.1.0 screenshots

These two screenshots were recorded with the 0.1.0 Python companion. To repeat that developer test on Steam/Proton, set `MOD_ZIP` to the 0.1.0 mod ZIP and `MCP_SERVER` to the installed wheel’s console executable. Use a populated hacking desktop and a Python environment containing the MCP SDK. Gamescope supplies the test display. [0.1.0 release artifacts](https://github.com/egor-fedorov/upload-labs-mcp/releases/tag/v0.1.0)

```bash
gamescope --backend headless -w 1280 -h 720 -W 1280 -H 720 -- \
  python scripts/real_game_smoke.py --zip "$MOD_ZIP" --server "$MCP_SERVER" \
    --demo dist/demo-capture
```

On the copied save, the harness moves the two connected hacking nodes into open space and waits for the reward notification to clear. It then saves the baseline, captures the first frame and invokes the game's disconnect signal through a temporary QA mod. The same camera position captures the second frame. The shipping mod only observes the change. The two PNGs and `change.json` are written to the demo directory. Another save can yield a different connection and different game-assigned IDs.
