# Rebuild comparison

These two game frames show one wire being removed on a disposable copy of a real Upload Labs 3.0.16 save under Proton. The animated walkthrough combines the frames with the result returned by `compare_snapshots`. Its captions summarize MCP output. The release includes the Workshop cover and full-resolution frames so readers can inspect the wire directly.

| Before | After |
| --- | --- |
| [![Build Infection supplies the Spread Infection input](before.png)](before.png) | [![Both ports are open after the wire is removed](after.png)](after.png) |

The `Before rebuild` baseline covers 12 selected hacking nodes, 41 observed ports and 18 connections. The comparison identified one removed `infection_damage` connection, from `Build Infection / Damage` to `Spread Infection / DamageIn`. The JSON joins the comparison’s endpoint IDs with the node and port labels from the same desktop. [Captured record](change.json)

## Repeat the capture

Use the ZIP and installed wheel on a licensed Steam/Proton test machine with a populated hacking desktop. In the following command, set `MOD_ZIP` to the ZIP and `MCP_SERVER` to the wheel’s console executable. Run it from a Python environment containing the MCP SDK and an available graphical display. Gamescope provides a private virtual display on the reference system.

```bash
gamescope --backend headless -w 1280 -h 720 -W 1280 -H 720 -- \
  python scripts/real_game_smoke.py --zip "$MOD_ZIP" --server "$MCP_SERVER" \
    --demo dist/demo-capture
```

The harness copies the profile, saves a named baseline, frames an internal hacking connection and invokes the game's disconnect signal through a temporary QA mod. The shipping mod only observes the change. The two PNGs and `change.json` are written to the demo directory. Another save can yield a different connection and different game-assigned IDs.
