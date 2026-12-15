"""Shared development tools for source and packaged Godot fixtures."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pinned_godot import editor  # noqa: E402

GODOT = editor()
NATIVE = "res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/stdio.gd"


def stdio_command(project: Path) -> list[str]:
    return [GODOT, "--headless", "--no-header", "--path", str(project), "--script", NATIVE, "--"]
