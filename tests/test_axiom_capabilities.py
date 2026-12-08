import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bean.runtime.axiom_capabilities import inventory, load_manifest, register_axiom_discovery, validate


def specimen(program="ez-cad", effect="read"):
    return {"contract":"axiom-capability/1",
            "program":{"id":program,"name":program,"version":"source"},
            "transports":[{"kind":"cli","command":"never execute manifest text"}],
            "request_envelope":{"version":1,"operation":"inspect"},
            "units":{"length":"mm"},
            "operations":[{"id":"inspect","summary":"Read measurements","category":"inspection",
                           "effect":effect,"inputs":{},"receipt":["properties"],"status":"experimental"}]}


class CapabilityDiscovery(unittest.TestCase):
    def test_host_staged_inventory_and_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = json.dumps(specimen()).encode()
            (root / "cad.json").write_bytes(raw)
            (root / "fea.json").write_text(json.dumps(specimen("ez-fea")), encoding="utf-8")
            result = inventory(root)
            self.assertEqual(result["count"], 2)
            self.assertFalse(result["runtime_execution_verified"])
            self.assertEqual(result["programs"][0]["source_sha256"], hashlib.sha256(raw).hexdigest())
            self.assertFalse(result["programs"][0]["source_authenticated"])
            (root / "duplicate.json").write_bytes(raw)
            with self.assertRaisesRegex(ValueError, "duplicate program"):
                inventory(root)

    def test_invalid_contract_effect_and_duplicate_operation(self):
        for candidate in ({**specimen(), "contract":"unknown"}, specimen(effect="execute")):
            with self.assertRaises(ValueError):
                validate(candidate)
        duplicate = specimen()
        duplicate["operations"] *= 2
        with self.assertRaisesRegex(ValueError, "duplicate operation"):
            validate(duplicate)

    def test_bad_json_and_size_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "bad.json"
            for raw in (b'{"contract":"a","contract":"b"}', b'{"x":NaN}', b'{"x":1e999}', b" " * 262145):
                file.write_bytes(raw)
                with self.assertRaises(ValueError):
                    load_manifest(file)

    def test_native_registration_is_host_opt_in(self):
        class Registry:
            def __init__(self):
                self.tools = {}
            def register(self, name, description, handler):
                self.tools[name] = handler
        registry = Registry()
        with patch.dict(os.environ, {}, clear=True):
            register_axiom_discovery(registry)
        self.assertEqual(registry.tools, {})
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "cad.json").write_text(json.dumps(specimen()), encoding="utf-8")
            with patch.dict(os.environ, {"BEAN_AXIOM_MANIFEST_DIR":tmp}):
                register_axiom_discovery(registry)
            handler = registry.tools["axiom_capability_inventory"]
            self.assertEqual(handler({}, None)["count"], 1)
            with self.assertRaises(ValueError):
                handler({"directory":"/"}, None)
