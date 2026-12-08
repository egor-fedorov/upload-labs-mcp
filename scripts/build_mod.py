"""Build the Godot Mod Loader archive from the mod's runtime resources."""

from pathlib import Path
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
MOD = Path("mods-unpacked/EgorFedorov-UploadLabsMCP")
RUNTIME_SUFFIXES = {".gd", ".gdshader", ".tscn", ".tres", ".json", ".svg", ".png", ".uid"}


def add_member(archive: ZipFile, name: str, data: bytes) -> None:
    # ZIP_STORED avoids compressor-version differences for these small packages.
    entry = ZipInfo(name)
    entry.create_system = 3
    entry.external_attr = 0o100644 << 16
    archive.writestr(entry, data)


def build(target: Path) -> None:
    sources = {}
    for path in (ROOT / MOD).rglob("*"):
        relative = path.relative_to(ROOT / MOD)
        if (
            path.is_file()
            and path.suffix in RUNTIME_SUFFIXES
            and not any(p.startswith(".") for p in relative.parts)
        ):
            sources[MOD / relative] = path
    sources[MOD / "LICENSE"] = ROOT / "LICENSE"
    target.parent.mkdir(exist_ok=True, parents=True)
    with ZipFile(target, "w") as archive:
        for name, source in sorted(sources.items()):
            add_member(archive, name.as_posix(), source.read_bytes())


if __name__ == "__main__":
    output = ROOT / "dist" / f"{MOD.name}.zip"
    build(output)
    print(output)
