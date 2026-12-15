"""Build the self-contained Workshop ZIP with the selected Godot release templates."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from pinned_godot import GODOT_VERSION, editor

ROOT = Path(__file__).resolve().parents[1]
MOD = Path("mods-unpacked/EgorFedorov-UploadLabsMCP")
RUNTIME_SUFFIXES = {".gd", ".gdshader", ".tscn", ".tres", ".json", ".svg", ".png", ".uid", ".md"}
# Changing these installed files requires a new client_installer.gd directory suffix
# and a migration plan for registrations pointing at the immutable v1 launcher.
V1_RUNTIME_SHA256 = "d17d47b4b14ac51fbaad1e8cf13ea4f8ba34dbf15c29790c88d67ea0fd77da0d"
TPZ_SHA256 = "f298490b8d44d934be425a5a65a51bf15f422428b229a06a6e11d9ffea248011"
TEMPLATE_URL = (
    "https://github.com/godotengine/godot-builds/releases/download/"
    f"{GODOT_VERSION}-stable/Godot_v{GODOT_VERSION}-stable_export_templates.tpz"
)
# SHA-256 of each unmodified member from the pinned upstream TPZ.
TEMPLATES = {
    "linux-x86_64": (
        "linux_release.x86_64",
        "d9f79ab89b5ae369aeed11c6052d402e8218cd503bf85b4a235f9c30c46a7c63",
    ),
    "windows-x86_64": (
        "windows_release_x86_64.exe",
        "d34d36f3be1a6c49c56525ae86469b92e4f417ddf0b43cf00dd80c385c4b0562",
    ),
}


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def mod_version() -> str:
    version = json.loads((ROOT / MOD / "manifest.json").read_text(encoding="utf-8"))["version_number"]
    rpc = (ROOT / MOD / "native/rpc.gd").read_text(encoding="utf-8")
    if not re.search(rf'^const VERSION := "{re.escape(version)}"$', rpc, re.MULTILINE):
        raise ValueError("The native server version must match the game manifest.")
    return version


def runtime_sources() -> dict[Path, Path]:
    return {
        source.relative_to(ROOT): source
        for source in (ROOT / MOD).rglob("*")
        if source.is_file()
        and source.suffix in RUNTIME_SUFFIXES
        and not any(p.startswith(".") for p in source.relative_to(ROOT / MOD).parts)
    }


def template_files(directory: Path, work: Path) -> dict[str, Path]:
    """Accept an official TPZ or its extracted release templates, with identical verification."""
    if directory.is_file():
        if digest(directory) != TPZ_SHA256:
            raise ValueError(f"The Godot {GODOT_VERSION} template archive has an unexpected SHA-256.")
        with ZipFile(directory) as upstream:
            for name, _ in TEMPLATES.values():
                with upstream.open(f"templates/{name}") as source, (work / name).open("wb") as target:
                    shutil.copyfileobj(source, target)
        directory = work
    result = {}
    for platform, (name, expected) in TEMPLATES.items():
        path = directory / name
        if not path.is_file() or digest(path) != expected:
            raise ValueError(
                f"Expected {name} with SHA-256 {expected}. Get the templates from {TEMPLATE_URL}"
            )
        result[platform] = path
    return result


def pack_program(work: Path, files: dict[str, str], name: str, godot: str) -> Path:
    companion = ROOT / "companion"
    inputs = work / "inputs.json"
    inputs.write_text(json.dumps(files), encoding="utf-8")
    (work / "project.godot").write_text("config_version=5\n", encoding="utf-8")
    env = {
        **os.environ,
        "XDG_DATA_HOME": str(work / "data"),
        "XDG_CONFIG_HOME": str(work / "config"),
        "XDG_CACHE_HOME": str(work / "cache"),
        "APPDATA": str(work / "data"),
    }
    output = work / name
    subprocess.run(
        [
            godot,
            "--headless",
            "--no-header",
            "--path",
            str(work),
            "--script",
            str(companion / "pack.gd"),
            "--",
            str(inputs),
            str(output),
        ],
        env=env,
        check=True,
        timeout=60,
    )
    return output


def build(target: Path, templates: Path, godot: str | None = None) -> None:
    godot = editor(godot)
    sources = runtime_sources()
    target.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        work = Path(temp).resolve()
        binaries = template_files(templates, work)
        program = {
            p.as_posix(): str(source) for p, source in sources.items() if p.is_relative_to(MOD / "native")
        }
        activation = MOD / "native/activation.gd"
        bootstrap = {
            "project.godot": str(ROOT / "companion/project.godot"),
            "main.tscn": str(ROOT / "companion/main.tscn"),
            ".godot/global_script_class_cache.cfg": str(ROOT / "companion/classes.cfg"),
            "bootstrap.gd": str(ROOT / "companion/bootstrap.gd"),
            activation.as_posix(): str(sources[activation]),
        }
        loader = pack_program(work, bootstrap, "bootstrap.pck", godot)
        pck = pack_program(work, program, "program.pck", godot)
        payload = {
            "program.bin": pck,
            "bootstrap.bin": loader,
            "launch.sh": ROOT / "companion/launch.sh",
            "MCP-LICENSE.txt": ROOT / "LICENSE",
        }
        for platform, binary in binaries.items():
            payload[f"{platform}.bin"] = binary
        for name in ("Godot-LICENSE.txt", "Godot-COPYRIGHT.txt"):
            payload[name] = ROOT / "companion/licenses" / name
        catalog = {
            "format": 1,
            "version": mod_version(),
            "engine": GODOT_VERSION,
            "files": {
                name: {"size": path.stat().st_size, "sha256": digest(path)} for name, path in payload.items()
            },
        }
        fixed = {name: info for name, info in catalog["files"].items() if name != "program.bin"}
        if hashlib.sha256(json.dumps(fixed, sort_keys=True).encode()).hexdigest() != V1_RUNTIME_SHA256:
            raise ValueError(
                "The installed v1 runtime changed. Migrate the client directory before shipping."
            )
        descriptor = work / "bundle.json"
        descriptor.write_bytes(json.dumps(catalog, indent=2, sort_keys=True).encode() + b"\n")
        sources[MOD / "LICENSE"] = ROOT / "LICENSE"
        sources[MOD / "companion/bundle.json"] = descriptor
        sources.update({MOD / "companion" / name: path for name, path in payload.items()})
        staged_zip = work / "release.zip"
        with ZipFile(staged_zip, "w") as archive:
            for name, source in sorted(sources.items()):
                entry = ZipInfo(name.as_posix())
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                # Fixed order, POSIX attributes, epoch ZIP timestamps and standard DEFLATE.
                archive.writestr(entry, source.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=6)
        staged_zip.replace(target)


def add_build_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--templates",
        type=Path,
        required=True,
        help=f"Official {GODOT_VERSION} TPZ or its extracted templates directory.",
    )
    parser.add_argument("--godot", help="Path to the matching Godot editor executable.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    add_build_args(cli)
    cli.add_argument("--out", type=Path, default=ROOT / "dist" / f"{MOD.name}.zip")
    args = cli.parse_args()
    build(args.out, args.templates, args.godot)
    print(args.out)
