"""Install or locate the editor that can write PCKs for the bundled export templates."""

import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile

GODOT_VERSION = "4.7.2"
RELEASE = GODOT_VERSION + "-stable"
WINDOWS = os.name == "nt"
BASE = f"Godot_v{RELEASE}_" + ("win64" if WINDOWS else "linux.x86_64")
ARCHIVE = BASE + (".exe.zip" if WINDOWS else ".zip")
SHA256 = (
    "731980f9608d61333e5baf54a2ef17210acc7a538446c0cb9969f002aca1e953"
    if WINDOWS
    else "cadd3204e728a35d3f13adb7fd0d7902636b79f6b95c40c265eb73b6c35329e4"
)
LOCAL = Path(__file__).resolve().parents[1] / "build/godot"
# Launch the editor directly with inherited pipes. Terminating a console wrapper
# would leave its child running against a temporary project on Windows.
BINARY = BASE + (".exe" if WINDOWS else "")


def editor(explicit: str | None = None) -> str:
    path = explicit or os.getenv("GODOT_BIN")
    if not path and (LOCAL / BINARY).is_file():
        path = str(LOCAL / BINARY)
    binary = shutil.which(path or "godot")
    help_text = f"Use Godot {GODOT_VERSION}.stable. Run python scripts/pinned_godot.py or set GODOT_BIN."
    if not binary:
        raise FileNotFoundError(f"Cannot find {path or 'godot'}. {help_text}")
    version = subprocess.check_output([binary, "--version"], text=True, timeout=15).strip()
    if not version.startswith(GODOT_VERSION + ".stable."):
        raise ValueError(f"{binary} reports {version}. {help_text}")
    return str(Path(binary).absolute())


def install() -> None:
    url = f"https://github.com/godotengine/godot-builds/releases/download/{RELEASE}/{ARCHIVE}"
    LOCAL.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=LOCAL) as temp:
        path = Path(temp) / ARCHIVE
        subprocess.run(
            [
                "curl",
                "--fail",
                "--silent",
                "--show-error",
                "--location",
                "--retry",
                "3",
                "--connect-timeout",
                "20",
                url,
                "--output",
                str(path),
            ],
            check=True,
            timeout=300,
        )
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != SHA256:
                raise ValueError(f"Unexpected digest for {ARCHIVE}")
        with ZipFile(path) as source:
            for name in [BINARY, BASE + "_console.exe"] if WINDOWS else [BINARY]:
                executable = Path(source.extract(name, temp))
                executable.chmod(0o755)
                executable.replace(LOCAL / name)
    print(editor(str(LOCAL / BINARY)))


if __name__ == "__main__":
    install()
