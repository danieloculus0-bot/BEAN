"""CLI for BEAN Core Interface v1.

    python -m bean.interface register-app ez-fea [--note "..."]      # prints the app's token once
    python -m bean.interface serve [--host 127.0.0.1] [--port 8765]
    python -m bean.interface ask   --app ez-fea --json request.json  # or '-' for stdin
    python -m bean.interface tell  --app ez-fea --json outcome.json
    python -m bean.interface know  --app ez-fea [--topic axial] [--decision dec_...]
    python -m bean.interface trace --app ez-fea dec_...

With BEAN_CORE_URL and BEAN_CORE_TOKEN set, ask/tell/know/trace go to the running server (the app is the
token's); otherwise they open the Core at --home / BEAN_CORE_HOME directly (shared, locked files).
"""
from __future__ import annotations

import argparse
import json
import os
import sys


def _body(path):
    if not path:
        return {}
    raw = sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
    return json.loads(raw)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m bean.interface", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--home", default=None, help="Core home (default BEAN_CORE_HOME or ~/.bean_core)")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("register-app")
    r.add_argument("app")
    r.add_argument("--note", default="")
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    for name in ("ask", "tell", "know", "trace"):
        c = sub.add_parser(name)
        c.add_argument("--app", default=os.environ.get("BEAN_APP"))
        if name in ("ask", "tell"):
            c.add_argument("--json", required=True, help="request body file, or - for stdin")
        if name == "know":
            c.add_argument("--topic")
            c.add_argument("--decision")
        if name == "trace":
            c.add_argument("decision_id")
    a = p.parse_args(argv)

    remote = os.environ.get("BEAN_CORE_URL") and a.cmd in ("ask", "tell", "know", "trace")
    if remote:
        from .client import BeanClient
        client = BeanClient()
        if a.cmd == "trace":
            out = client.trace(a.decision_id)
        elif a.cmd == "know":
            out = client.know(**{k: v for k, v in (("topic", a.topic), ("decision_id", a.decision)) if v})
        else:
            out = getattr(client, a.cmd)(**_body(a.json))
        print(json.dumps(out, indent=2, sort_keys=True, default=str))
        return 0

    from .core import BeanCore, InterfaceError
    core = BeanCore(a.home)
    try:
        if a.cmd == "register-app":
            token = core.register_app(a.app, a.note)
            print(json.dumps({"app": a.app, "token": token,
                              "note": "Shown once. Store it as a secret; BEAN keeps only its hash."}, indent=2))
        elif a.cmd == "serve":
            from .server import serve
            httpd = serve(core, a.host, a.port)
            print(json.dumps({"serving": f"http://{a.host}:{httpd.server_address[1]}", **core.health()}), flush=True)
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                httpd.server_close()
        else:
            if not a.app:
                raise InterfaceError("invalid_field", "--app (or BEAN_APP) is required")
            if a.cmd == "trace":
                out = core.know(a.app, decision_id=a.decision_id)
            elif a.cmd == "know":
                out = core.know(a.app, topic=a.topic, decision_id=a.decision)
            else:
                body = _body(a.json)
                body.pop("app", None)
                out = getattr(core, a.cmd)(a.app, **body)
            print(json.dumps(out, indent=2, sort_keys=True, default=str))
    except InterfaceError as exc:
        print(json.dumps({"error": {"code": exc.code, "message": str(exc)}}), file=sys.stderr)
        return 2
    finally:
        core.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
