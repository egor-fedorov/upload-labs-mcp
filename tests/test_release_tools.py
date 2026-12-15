import hashlib
import json
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
    from pinned_godot import editor
    from steam_vdf import read_vdf

    check_links = runpy.run_path(str(SCRIPTS / "build_rc.py"))["check_release_links"]
    staging = runpy.run_path(str(SCRIPTS / "stage_workshop.py"))
    stage_workshop = staging["stage"]
    release_notes = runpy.run_path(str(SCRIPTS / "release_notes.py"))["release_notes"]


class ReleaseToolsTests(unittest.TestCase):
    def test_mismatched_editor_fails_before_packing(self):
        with (
            patch("shutil.which", return_value="godot"),
            patch("subprocess.check_output", return_value="4.8.stable"),
        ):
            with self.assertRaisesRegex(ValueError, "4.7.2.*pinned_godot.*GODOT_BIN"):
                editor()

    def test_draft_notes_require_one_dated_nonempty_section(self):
        heading = "## 0.3.0 — 2026-12-12\n"
        text = "## Unreleased\n- Later\n" + heading + "\n### Fixed\n\n- Ready\n\n## 0.2.0\n- Earlier"
        for _ in range(2):
            self.assertEqual(release_notes(text, "v0.3.0"), "### Fixed\n\n- Ready\n")
        for invalid in (text + "\n" + heading, heading, text.replace("Ready", ""), "## 0.3.01\n- Other"):
            with self.assertRaises(ValueError):
                release_notes(invalid, "v0.3.0")

    def test_release_links_and_install_pins_use_package_version(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "docs").mkdir()
        readme = root / "README.md"
        workshop = root / "docs/workshop-description.txt"
        repo = "https://github.com/egor-fedorov/upload-labs-mcp"
        raw = "https://raw.githubusercontent.com/egor-fedorov/upload-labs-mcp"
        for doc in (readme, workshop):
            doc.write_text(f"[issue]({repo}/issues)\nUpload Labs 3.0.16", encoding="utf-8")
        for doc in (readme, workshop):
            for ref in (
                f"[guide]({repo}/blob/v0.1.0/README.md#install)",
                f"[skills]({repo}/tree/v0.1.0/src)",
                f"[url={repo}/releases/tag/v0.1.0]Download[/url]",
                f"{raw}/v0.1.0/docs/media/compare-rebuild.gif",
                f"{repo}/releases/download/v0.1.0/archive.zip",
                f"{repo}/releases/download/v0.2.0/upload_labs_mcp-0.1.0-py3-none-any.whl",
                "uvx upload-labs-mcp@0.1.0 doctor",
            ):
                with self.subTest(document=doc.name, ref=ref):
                    doc.write_text(ref, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, rf"{doc.name}:1: expected"):
                        check_links(root, "0.2.0")
                    doc.write_text(ref.replace("0.1.0", "0.2.0"), encoding="utf-8")
                    check_links(root, "0.2.0")

    def test_public_staging_requires_the_reviewed_self_contained_zip(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        assets = root / "release"
        assets.mkdir()
        mod = assets / "EgorFedorov-UploadLabsMCP.zip"
        mod_folder = Path("mods-unpacked/EgorFedorov-UploadLabsMCP")
        (root / mod_folder).mkdir(parents=True)
        version = {"version_number": "0.2.0"}
        (root / mod_folder / "manifest.json").write_text(json.dumps(version), encoding="utf-8")
        with ZipFile(mod, "w") as archive:
            archive.writestr(f"{mod_folder.as_posix()}/manifest.json", json.dumps(version))
            archive.writestr(f"{mod_folder.as_posix()}/companion/bundle.json", '{"version":"0.2.0"}')
        digest = hashlib.sha256(mod.read_bytes()).hexdigest()
        sums = f"{digest}  {mod.name}\n"
        (assets / "SHA256SUMS").write_text(sums, encoding="utf-8")
        media = root / "docs/media"
        media.mkdir(parents=True)
        (media / "workshop-cover.jpg").write_bytes(b"preview")
        (root / "docs/workshop-description.txt").write_text("Gallery", encoding="utf-8")
        notes_file = root / "docs/workshop-notes/0.2.0.txt"
        notes_file.parent.mkdir()
        notes = 'Factory Analyzer 0.2.0\n\n• Choose "Copy MCP URL".\n• Read saved baselines.'
        audit = root / "docs/rc-0.2.0.md"
        destination = root / "workshop"
        with patch.dict(stage_workshop.__globals__, ROOT=root):
            wrong = sums.replace(digest, "0" * 64)
            audit.write_text(f"## Release artifacts\n{wrong}\n## Earlier\n{sums}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Reviewed release artifacts"):
                stage_workshop(assets, destination, public=True)
            self.assertFalse(destination.exists())
            with self.assertRaises(FileNotFoundError) as missing:
                stage_workshop(assets, destination)
            self.assertEqual(missing.exception.filename, str(notes_file))
            notes_file.write_text(" \n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Workshop change notes are empty"):
                stage_workshop(assets, destination)
            self.assertFalse(destination.exists())
            notes_file.write_text(notes + "\n", encoding="utf-8", newline="\r\n")
            config = stage_workshop(assets, destination)
            private = read_vdf(config)["workshopitem"]
            self.assertEqual(private["visibility"], "2")
            self.assertEqual(private["changenote"], notes)
            (media / "workshop").mkdir()
            for name in ("before", "after", "tools"):
                (media / "workshop" / f"{name}.png").write_bytes(name.encode())
            assets_text = "".join(
                f"{hashlib.sha256((root / p).read_bytes()).hexdigest()}  {p}\n"
                for p in staging["workshop_files"]("0.2.0")
            )
            audit.write_text(f"## Release artifacts\n{sums}{assets_text}", encoding="utf-8")
            stage_workshop(assets, destination, public=True)
            public = read_vdf(config)["workshopitem"]
            self.assertEqual(public["visibility"], "0")
            self.assertEqual(public["changenote"], notes)
            self.assertEqual((destination / "content" / mod.name).read_bytes(), mod.read_bytes())
            (media / "workshop/tools.png").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Reviewed Workshop files"):
                stage_workshop(assets, destination, public=True)
            (assets / "SHA256SUMS").write_text(sums + f"{digest}  stale.whl\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "checksum file"):
                stage_workshop(assets, destination, public=True)
