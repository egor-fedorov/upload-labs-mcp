"""Prepare the verified release ZIP and SteamCMD update file for our existing Workshop item."""

import argparse
import hashlib
import json
import shutil
import tomllib
from email.parser import BytesParser
from pathlib import Path
from zipfile import ZipFile

from build_mod import MOD, ROOT
from check_pypi_wheel import check_checksum, reviewed_artifacts

ITEM_ID = "3852842754"


def stage(pair: Path, destination: Path, public: bool = False) -> Path:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    mod = pair / (MOD.name + ".zip")
    wheel = pair / f"upload_labs_mcp-{version}-py3-none-any.whl"
    digests = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (mod, wheel)}
    sums = "".join(f"{digest}  {name}\n" for name, digest in digests.items())
    if sums != (pair / "SHA256SUMS").read_text():
        raise ValueError("The package hashes differ from the release checksum file.")
    if public:
        reviewed = reviewed_artifacts(ROOT / "docs/rc-plan.md")
        for name, digest in digests.items():
            check_checksum(reviewed, name, digest, "Reviewed release artifacts")
    with ZipFile(mod) as archive:
        manifest = json.loads(archive.read(f"{MOD.as_posix()}/manifest.json"))
    with ZipFile(wheel) as archive:
        (metadata,) = [p for p in archive.namelist() if p.endswith(".dist-info/METADATA")]
        wheel_version = BytesParser().parsebytes(archive.read(metadata))["Version"]
    if version != manifest["version_number"] or version != wheel_version:
        raise ValueError("The release, wheel and mod versions must match.")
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
        "changenote": f"Upload Labs MCP {version}",
    }

    # Keep line breaks in the quoted Valve KeyValues description.
    def quoted(value: str) -> str:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    config = content.parent / "item.vdf"
    rows = (f"    {quoted(key)} {quoted(value)}" for key, value in fields.items())
    config.write_text('"workshopitem"\n{\n' + "\n".join(rows) + "\n}\n", encoding="utf-8")
    return config


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--public", action="store_true", help="Prepare a public update to the existing item.")
    options = parser.parse_args()
    print(stage(options.pair, options.out, options.public))
