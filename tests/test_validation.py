import json
import tempfile
import unittest
from pathlib import Path

from test_history import document

from upload_labs_mcp.contracts import MAX_GODOT_INT, MAX_SAFE_INT, MIN_GODOT_INT, DomainError, SnapshotDoc
from upload_labs_mcp.history import History
from upload_labs_mcp.transport import WireError, request_at, strict_json


def detailed(port_value, metadata):
    unavailable = {"state": "unavailable", "unit": None}
    port = {
        "id": "p",
        "name": "",
        "direction": "internal",
        "resource": None,
        "source": None,
        "targets": [],
        "count": port_value,
        "production": None,
        "required": None,
        "metrics": {"count": metadata, "production": unavailable, "required": unavailable},
    }
    return {**document(), "nodes": [{"id": "n", "name": "", "type": "another_mod", "ports": [port]}]}


class ArchiveValidationTests(unittest.TestCase):
    def test_numeric_domain_preserves_finite_floats_and_exact_int64(self):
        for value in (MIN_GODOT_INT, MAX_GODOT_INT):
            self.assertEqual(strict_json(str(value)), value)
            SnapshotDoc.model_validate(
                detailed(None, {"state": "exact_integer", "exact": str(value), "unit": None})
            )
        for value in (0, MAX_SAFE_INT, 1e308, 1e-300):
            doc = detailed(value, {"state": "observed", "unit": None, "future_label": "future value"})
            SnapshotDoc.model_validate(strict_json(json.dumps(doc)))
        self.assertEqual(strict_json(rb'"\ud83c\udfae"'), "🎮")

    def test_import_rejects_malformed_documents_before_retaining_them(self):
        archive = "1" * 32
        with tempfile.TemporaryDirectory() as state:
            history = History(state_dir=Path(state))
            target = history.archive_dir() / (archive + ".json")
            target.parent.mkdir()
            for doc in (
                {**document(), "schema_version": True},
                {**document(), "schema_version": 1.0},
                {**document(), "third_party_extension": 10**400},
                {**document(), "third_party_extension": "\ud800"},
                detailed(None, {"state": "exact_integer", "exact": str(MAX_GODOT_INT + 1), "unit": None}),
                detailed(MAX_SAFE_INT + 1, {"state": "observed", "unit": None}),
                detailed(0, {"state": "observed", "unit": None, "value": 700}),
            ):
                target.write_text(json.dumps(doc))
                with self.subTest(doc=doc), self.assertRaises(DomainError) as error:
                    history.open(archive)
                self.assertEqual(error.exception.code, "archive_invalid")
                self.assertFalse(history.entries)


class RequestValidationTests(unittest.IsolatedAsyncioTestCase):
    async def test_unencodable_parameters_get_a_stable_input_error(self):
        for invalid in ("\ud800", float("inf")):
            with self.subTest(invalid=invalid), self.assertRaises(WireError) as error:
                await request_at(1, "get_node", id=invalid)
            self.assertEqual((error.exception.code, error.exception.stage), ("bad_request", "input"))
