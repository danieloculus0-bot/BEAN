import json
import unittest
from unittest.mock import patch, Mock
from bean.runtime import cad_bridge as c

class CadBridgeTests(unittest.TestCase):
    def test_missing_runtime(self):
        o=Mock()
        with patch.object(c,"CAD_PYTHON",Mock(**{"is_file.return_value":False})):
            c.register_cad(o)
            o.register.assert_not_called()
            self.assertEqual(c.cad_reason({"model":{} })["status"],"failed")
    def test_contract(self):
        with self.assertRaises(ValueError): c.cad_reason({"operation":"export","model":{}})
        with self.assertRaises(ValueError): c.cad_reason({"operation":"inspect","model":{},"command":"ls"})
    def test_result_status(self):
        path=Mock(**{"is_file.return_value":True})
        with patch.object(c,"CAD_PYTHON",path),patch.object(c.os,"access",return_value=True),patch.object(c.subprocess,"run") as run:
            for code,passed,status in [(0,True,"success"),(2,False,"failed")]:
                run.return_value=Mock(returncode=code,stdout=json.dumps({"ok":True,"version":1,"operation":"verify","passed":passed}).encode())
                self.assertEqual(c.cad_reason({"operation":"verify","model":{}})["status"],status)
                self.assertEqual(run.call_args.kwargs["timeout"],45)
