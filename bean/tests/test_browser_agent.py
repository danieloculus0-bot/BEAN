import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from bean.runtime.browser_agent import Workspace, make_server, select_database

class BrowserAgentTests(unittest.TestCase):
    def test_real_http_and_memory_restart(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root); db=root/"data"/"memory.db"; work=root/"work"
            for phase in range(2):
                ws=Workspace(db,work); server,token=make_server(ws)
                t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
                url="http://127.0.0.1:"+str(server.server_port)
                def call(path,data=None,auth=True):
                    headers={"Content-Type":"application/json"}
                    if auth: headers["Authorization"]="Bearer "+token
                    req=Request(url+path,data=None if data is None else json.dumps(data).encode(),headers=headers)
                    with urlopen(req,timeout=10) as response: return response.read()
                try:
                    self.assertIn(b"BEAN Workspace",call("/"))
                    self.assertIn(b"api/status",call("/app.js"))
                    self.assertEqual(json.loads(call("/api/status"))["runtime"],"python_bean_core")
                    with self.assertRaises(HTTPError) as e: call("/api/status",auth=False)
                    self.assertEqual(e.exception.code,401)
                    if phase==0:
                        note=json.loads(call("/api/memory/remember",{"note":"fixture zirconium 48291"}))
                        event=note["id"]
                    else:
                        items=json.loads(call("/api/memory/recall",{"query":"zirconium"}))
                        self.assertEqual(items[0]["id"],event)
                finally:
                    server.shutdown();server.server_close();t.join()
            self.assertEqual(select_database(str(db)),db.resolve())
    def test_non_core_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            db=Path(root)/"bad.db";db.write_bytes(b"not a database")
            with self.assertRaises(Exception): Workspace(db,Path(root)/"work")
if __name__=="__main__": unittest.main()
