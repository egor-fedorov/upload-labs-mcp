"""Build the complete Workshop release twice from clean temporary directories."""

import argparse
import re
import shutil
import tempfile
import zlib
from pathlib import Path

from build_mod import MOD, ROOT, add_build_args, build, digest, mod_version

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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    add_build_args(parser)
    parser.add_argument("--out", type=Path, default=ROOT / "dist/rc")
    args = parser.parse_args()
    if zlib.ZLIB_RUNTIME_VERSION != "1.3.2":
        raise SystemExit(
            "Release compression requires upstream zlib 1.3.2. Use uv run --managed-python "
            "--python 3.11.16 --no-project python scripts/build_rc.py with the same arguments. "
            "For a development ZIP, scripts/build_mod.py accepts the host compressor."
        )
    version = mod_version()
    check_release_links(ROOT, version)
    target = args.out.resolve()
    target.mkdir(parents=True, exist_ok=True)
    name = f"{MOD.name}.zip"
    if any(p.name not in {name, "SHA256SUMS"} for p in target.iterdir()):
        raise ValueError(f"Use a clean RC destination: {target}")
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        first, second = [Path(temp) / subdir / name for subdir in ("first", "second")]
        build(first, args.templates, args.godot)
        build(second, args.templates, args.godot)
        checksum = digest(first)
        if digest(second) != checksum:
            raise RuntimeError("Independent builds produced different release ZIPs.")
        shutil.copyfile(first, target / name)
        row = f"{checksum}  {name}\n"
        (target / "SHA256SUMS").write_bytes(row.encode("ascii"))
        print(f"Verified two identical builds for {version} in {target}")
        print(row, end="")


if __name__ == "__main__":
    main()
