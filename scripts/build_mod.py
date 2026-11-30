"""Build the ZIP layout expected by Godot Mod Loader."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
MOD = Path("mods-unpacked/EgorFedorov-UploadLabsMCP")


def main() -> None:
    target = ROOT / "dist" / f"{MOD.name}.zip"
    target.parent.mkdir(exist_ok=True)
    with ZipFile(target, "w") as archive:
        for name in (
            "manifest.json",
            "mod_main.gd",
            "graph.gd",
            "pager.gd",
            "settings_panel.tscn",
            "LICENSE",
        ):
            source = ROOT / "LICENSE" if name == "LICENSE" else ROOT / MOD / name
            entry = ZipInfo((MOD / name).as_posix())
            archive.writestr(entry, source.read_bytes(), compress_type=ZIP_DEFLATED)
    print(target)


if __name__ == "__main__":
    main()
