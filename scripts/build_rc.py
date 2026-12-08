"""Build and compare two clean copies of a candidate ZIP and Python wheel."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from email.parser import BytesParser
from importlib.metadata import version
from pathlib import Path
from zipfile import ZipFile

from build_mod import MOD, ROOT, add_member, build

BACKEND = "84.2.1"
RELEASE_REF = re.compile(
    r"https://(?:github\.com/egor-fedorov/upload-labs-mcp/(?:blob|tree|releases/(?:tag|download))/"
    r"|raw\.githubusercontent\.com/egor-fedorov/upload-labs-mcp/(?:refs/tags/)?)"
    r"([^/\s?#)\]]+)"
)
COMPANION_PIN = re.compile(r"\b(?:upload-labs-mcp@|upload_labs_mcp-)([0-9][\w.]*)")


def check_release_links(root: Path, version: str) -> None:
    for path in ("README.md", "docs/workshop-description.txt"):
        lines = (root / path).read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines, start=1):
            for pattern, expected in ((RELEASE_REF, f"v{version}"), (COMPANION_PIN, version)):
                for actual in pattern.findall(line):
                    if actual != expected:
                        raise ValueError(f"{path}:{number}: expected {expected}, found {actual}")


def build_pair(stage: Path, expected: str) -> dict[str, str]:
    source = stage / "source"
    out = stage / "artifacts"
    source.mkdir(parents=True)
    out.mkdir()
    for name in ("README.md", "LICENSE", "pyproject.toml"):
        shutil.copyfile(ROOT / name, source / name)
    shutil.copytree(
        ROOT / "src", source / "src", ignore=shutil.ignore_patterns("*.egg-info", "__pycache__", "*.pyc")
    )
    build(out / f"{MOD.name}.zip")
    env = {**os.environ, "SOURCE_DATE_EPOCH": "315532800", "PYTHONHASHSEED": "0", "TZ": "UTC"}
    subprocess.run(
        [
            sys.executable,
            "-c",
            "from setuptools import build_meta; import sys; build_meta.build_wheel(sys.argv[1])",
            str(out),
        ],
        cwd=source,
        env=env,
        stdout=subprocess.DEVNULL,
        check=True,
    )
    (wheel,) = out.glob("*.whl")
    normalized = wheel.with_suffix(".tmp")
    with ZipFile(wheel) as archive, ZipFile(normalized, "w") as canonical:
        (metadata_file,) = (name for name in archive.namelist() if name.endswith(".dist-info/METADATA"))
        actual = BytesParser().parsebytes(archive.read(metadata_file))["Version"]
        if actual != expected:
            raise ValueError(f"Wheel version {actual} differs from manifest {expected}")
        for name in sorted(archive.namelist(), key=lambda n: (".dist-info/" in n, n)):
            add_member(canonical, name, archive.read(name))
    normalized.replace(wheel)
    with ZipFile(out / f"{MOD.name}.zip") as archive:
        if json.loads(archive.read(f"{MOD}/manifest.json"))["version_number"] != expected:
            raise ValueError("Packaged mod version mismatch")
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(out.iterdir())}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist/rc")
    args = parser.parse_args()
    if version("setuptools") != BACKEND:
        parser.exit(1, f"Use the RC build environment with setuptools=={BACKEND}.\n")
    expected = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    check_release_links(ROOT, expected)
    if json.loads((ROOT / MOD / "manifest.json").read_text())["version_number"] != expected:
        raise ValueError("Set the mod manifest and Python package to the same version")
    with tempfile.TemporaryDirectory() as work:
        first, second = (Path(work) / label for label in ("first", "second"))
        hashes = build_pair(first, expected)
        if hashes != build_pair(second, expected):
            raise RuntimeError("Independent source copies produced different release artifacts")
        out = args.out.resolve()
        out.mkdir(parents=True, exist_ok=True)
        for previous in out.glob("*.whl"):
            if previous.name not in hashes:
                raise ValueError(f"Use a clean RC destination. It already contains {previous.name}.")
        for name in hashes:
            shutil.copyfile(first / "artifacts" / name, out / name)
        checksum = "".join(f"{digest}  {name}\n" for name, digest in hashes.items())
        (out / "SHA256SUMS").write_text(checksum)
        print(f"Verified two identical builds for {expected} in {out}")
        print(checksum, end="")


if __name__ == "__main__":
    main()
