"""Minimal HTTP client for BEAN Core Interface v1 (stdlib only; safe to vendor into any application).

    from bean.interface.client import BeanClient
    bean = BeanClient("http://127.0.0.1:8765", token)
    d = bean.ask(task_kind="axial_bar", situation={...}, options={"coarse": 1, "fine": 16, "ask": None})
    bean.tell(decision_id=d["decision_id"], success=True, source="closed_form_check")
    bean.know()                      # agenda;  bean.know(topic="axial")  /  bean.know(decision_id=...)
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request


class BeanClientError(RuntimeError):
    def __init__(self, status, code, message):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code = status, code


class BeanClient:
    def __init__(self, url=None, token=None, timeout=30):
        self.url = (url or os.environ.get("BEAN_CORE_URL") or "http://127.0.0.1:8765").rstrip("/")
        self.token = token or os.environ.get("BEAN_CORE_TOKEN")
        self.timeout = timeout

    def _call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json",
                                              **({"Authorization": f"Bearer {self.token}"} if self.token else {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            try:
                err = json.loads(exc.read())["error"]
            except Exception:  # not a BEAN error body
                raise BeanClientError(exc.code, "http_error", str(exc)) from None
            raise BeanClientError(exc.code, err["code"], err["message"]) from None

    def health(self):
        return self._call("GET", "/v1/health")

    def ask(self, **body):
        return self._call("POST", "/v1/ask", body)

    def tell(self, **body):
        return self._call("POST", "/v1/tell", body)

    def know(self, **body):
        return self._call("POST", "/v1/know", body)

    def trace(self, decision_id):
        return self._call("GET", f"/v1/decisions/{decision_id}")
