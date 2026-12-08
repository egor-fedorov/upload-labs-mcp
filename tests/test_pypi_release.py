"""Verify that the public wheel has one unambiguous checksum in each release record."""

import hashlib
import runpy
import tempfile
import unittest
from pathlib import Path

CHECKER = Path(__file__).resolve().parents[1] / "scripts" / "check_pypi_wheel.py"
check_release = runpy.run_path(str(CHECKER))["check_release"]


class ReleaseChecksumTests(unittest.TestCase):
    def setUp(self):
        self.pair = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.name = "upload_labs_mcp-0.1.0-py3-none-any.whl"
        wheel = b"reviewed wheel fixture"
        (self.pair / self.name).write_bytes(wheel)
        self.digest = hashlib.sha256(wheel).hexdigest()
        self.row = f"{self.digest}  {self.name}\n"
        self.audit = self.pair / "rc-plan.md"
        self.sums = self.pair / "SHA256SUMS"

    def write_records(self, sums: str, audit: str):
        self.sums.write_text(sums, encoding="utf-8")
        self.audit.write_text(
            f"## Release artifacts\n{audit}\n## Earlier candidate\n{self.row}", encoding="utf-8"
        )

    def test_only_current_release_artifacts_can_authorize_wheel(self):
        zip_row = f"{'0' * 64}  EgorFedorov-UploadLabsMCP.zip\n"
        self.write_records(zip_row + self.row, zip_row + self.row)
        self.assertEqual(check_release(self.pair, "v0.1.0", self.audit), (self.name, self.digest))
        self.write_records(zip_row + self.row, zip_row)
        with self.assertRaisesRegex(ValueError, "Reviewed release artifacts"):
            check_release(self.pair, "v0.1.0", self.audit)

    def test_duplicate_wheel_checksum_in_either_record_fails(self):
        for duplicate in (self.row, f"{'0' * 64} *{self.name}\n"):
            for record in ("release", "audit"):
                with self.subTest(duplicate=duplicate, record=record):
                    rows = self.row + duplicate
                    if record == "release":
                        self.write_records(rows, self.row)
                    else:
                        self.write_records(self.row, rows)
                    with self.assertRaisesRegex(ValueError, "exactly one"):
                        check_release(self.pair, "v0.1.0", self.audit)
