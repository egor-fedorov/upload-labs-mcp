# Contributing to Upload Labs MCP

Use the bug, feature or skill form to describe a problem in terms a player can reproduce. For connection issues, include the component versions and the status shown in MCP Server preferences. If you have prepared the local client, run the copied doctor command with `--json` and include the stage and code. A small synthetic layout usually suffices to reproduce a graph problem. [Open an issue](https://github.com/egor-fedorov/upload-labs-mcp/issues/new/choose)

## Develop and test

From the checkout, install Python 3.11 or newer, uv and Godot 4.7.2 (available as `godot` on PATH). Run the checks used by CI.

```bash
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked ty check
uv run --locked python -m unittest discover -s tests -v
```

For dependency changes, update `pyproject.toml`, run `uv lock` and include the lockfile in the PR. The integration suite launches headless Godot on a disposable desktop and exercises embedded HTTP and native stdio alongside the Python reference server. Each test uses its own settings and archive directory.

For an analytical change, include a small example with a known answer. A resource crossing the group boundary should identify the two physical ports. A compact snapshot can leave the resource unknown. New claims about game mechanics need a reproducible observation in the supported build. Game adapter and packaging changes also need a check against the built Workshop ZIP and its packaged native clients. [Analysis contract](docs/analysis.md) · [Game adapter](docs/game-adapter.md) · [Candidate verification](docs/rc-0.3.0.md)

## Contribute a skill

Choose a player question that requires several tool calls or a non-obvious interpretation. Add an English `SKILL.md` under `src/upload_labs_mcp/skills/<name>/`. Use a lowercase, hyphenated name matching the directory and a frontmatter description that explains when to use it. Describe how to select the scope, obtain evidence, and handle an incomplete result. Keep node and archive IDs in examples as inputs the assistant obtains at runtime.

Exercise the workflow against a small desktop or archived snapshot. Include the player's question, the expected answer and the evidence in the PR. Run `uv run python scripts/generate_native_contract.py` and verify that both native transports list the skill and serve its exact bytes. [Bundled skills](src/upload_labs_mcp/skills)

## Submit a change

Open a pull request against `main` with an English Conventional Commit subject, such as `feat(analysis): summarize resource connections`. Describe the player-visible outcome and report which checks you ran.

Record each change a player or MCP client can observe under `Unreleased` in [CHANGELOG.md](CHANGELOG.md). Use one bullet per change and group related entries under headings such as `Added`, `Changed`, `Fixed`, `Removed` or `Compatibility`. For a fix, name the affected behavior and the condition that triggered it. For an API or compatibility change, specify the affected clients, data or versions. Put setup commands and migration steps in the [installation guide](docs/installation.md).

Issue forms set `bug` or `enhancement` and `needs triage`. During review, use `skills` for agent workflows, `compatibility` for version or runtime problems, and `documentation` for guide changes. Reserve `good first issue` for tasks with a clear starting point and a verifiable result.
