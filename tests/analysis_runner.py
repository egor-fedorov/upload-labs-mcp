"""Send labeled and frozen regression cases to the native analysis worker."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from support import GODOT, ROOT

MOD = Path("mods-unpacked/EgorFedorov-UploadLabsMCP/native")


def run_cases(docs, cases):
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp)
        (path / "project.godot").write_text('config_version=5\n[application]\nconfig/name="NativeAnalysis"\n')
        native = path / MOD
        native.mkdir(parents=True)
        for script in [
            *(ROOT / MOD).glob("analysis*.gd"),
            ROOT / MOD / "graph_index.gd",
            ROOT / MOD / "json_wire.gd",
            ROOT / MOD / "history_model.gd",
            ROOT / MOD / "schema.gd",
            ROOT / MOD / "json_size.gd",
        ]:
            shutil.copy(script, native)
        shutil.copy(ROOT / "tests/native_analysis_fixture.gd", path)
        (path / "docs.jsonl").write_text("".join(json.dumps(doc) + "\n" for doc in docs))
        (path / "cases.json").write_text(json.dumps(cases))
        run = subprocess.run(
            [GODOT, "--headless", "--path", temp, "--script", "native_analysis_fixture.gd"],
            capture_output=True,
            text=True,
            timeout=60,
            env={**os.environ, "XDG_DATA_HOME": temp},
        )
        logs = run.stdout + run.stderr
        assert run.returncode == 0, logs
        assert "SCRIPT ERROR" not in logs, logs
        return json.loads((path / "out.json").read_text(encoding="utf-8"))["results"]


class AnalysisError(ValueError):
    pass


def analyze(doc, op, before=None, stale=False, **args):
    case = dict(doc=0, op=op, args=args, stale=stale)
    docs = [doc]
    if before is not None:
        case["before"] = 1
        docs.append(before)
    (outcome,) = run_cases(docs, [case])
    if "error" in outcome:
        raise AnalysisError(outcome["error"]["hint"])
    return outcome["result"]


def query_graph_data(graph, mode, *, stale=False, **args):
    return analyze(graph, "query", mode=mode, stale=stale, **args)


def compare_data(before, after):
    return analyze(after, "compare", before)


def diagnose_data(graph, before=None, **args):
    return analyze(graph, "diagnose", before, **args)
