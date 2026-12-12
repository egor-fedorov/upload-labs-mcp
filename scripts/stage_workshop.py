"""Prepare the verified release ZIP and SteamCMD update file for our existing Workshop item."""

import argparse
import json
import shutil
from pathlib import Path
from zipfile import ZipFile

from build_mod import MOD, ROOT, digest
from check_pypi_wheel import check_checksum, reviewed_artifacts

ITEM_ID = "3852842754"


def workshop_files(version: str) -> list[str]:
    return [
        "docs/workshop-description.txt",
        f"docs/workshop-notes/{version}.txt",
        "docs/media/workshop-cover.jpg",
        *(f"docs/media/workshop/{name}.png" for name in ("before", "after", "tools")),
    ]


def stage(release: Path, destination: Path, public: bool = False) -> Path:
    version = json.loads((ROOT / MOD / "manifest.json").read_text(encoding="utf-8"))["version_number"]
    mod = release / (MOD.name + ".zip")
    checksum = digest(mod)
    sums = f"{checksum}  {mod.name}\n"
    if sums != (release / "SHA256SUMS").read_text(encoding="ascii"):
        raise ValueError("The Workshop ZIP differs from the release checksum file.")
    if public:
        reviewed = reviewed_artifacts(ROOT / "docs" / f"rc-{version}.md")
        check_checksum(reviewed, mod.name, checksum, "Reviewed release artifacts")
        for asset in workshop_files(version):
            check_checksum(reviewed, asset, digest(ROOT / asset), "Reviewed Workshop files")
    with ZipFile(mod) as archive:
        manifest = json.loads(archive.read(f"{MOD.as_posix()}/manifest.json"))
        bundle = json.loads(archive.read(f"{MOD.as_posix()}/companion/bundle.json"))
        if version != manifest["version_number"] or version != bundle["version"]:
            raise ValueError("The release, helper and mod versions must match.")
    notes_file = ROOT / "docs/workshop-notes" / f"{version}.txt"
    notes = notes_file.read_text(encoding="utf-8").strip()
    if not notes:
        raise ValueError(f"Workshop change notes are empty: {notes_file}")
    content = destination.resolve() / "content"
    content.mkdir(parents=True, exist_ok=True)
    if any(p.name != mod.name or not p.is_file() or p.is_symlink() for p in content.iterdir()):
        raise ValueError("Use a staging directory with only the release mod ZIP in content/.")
    cover = ROOT / "docs/media/workshop-cover.jpg"
    if not 0 < cover.stat().st_size < 1024 * 1024:
        raise ValueError("Provide a Workshop preview smaller than 1 MiB.")
    shutil.copyfile(mod, content / mod.name)
    fields = {
        "appid": "3606890",
        "publishedfileid": ITEM_ID,
        "contentfolder": str(content),
        "previewfile": str(cover),
        "visibility": "0" if public else "2",
        "title": "Upload Labs MCP — Factory Analyzer",
        "description": (ROOT / "docs/workshop-description.txt").read_text(encoding="utf-8").strip(),
        "changenote": notes,
    }

    # Keep line breaks in the Workshop description and change notes.
    def quoted(value: str) -> str:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    config = content.parent / "item.vdf"
    rows = (f"    {quoted(key)} {quoted(value)}" for key, value in fields.items())
    config.write_text('"workshopitem"\n{\n' + "\n".join(rows) + "\n}\n", encoding="utf-8", newline="\n")
    return config


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", "--pair", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--public", action="store_true", help="Prepare a public update to the existing item.")
    options = parser.parse_args()
    print(stage(options.release, options.out, options.public))
