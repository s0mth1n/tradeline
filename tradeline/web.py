"""A local web page for the award memo: python -m tradeline.web [--port 8765] [--no-open]

Standard library only, no network beyond localhost, no model. It shows the same memo the command line prints, with sources
one click away, and records approve or reject through the same decision log (`tradeline.decide`), so the page and the CLI
share one hash-chained file per package. Nothing here places an order. Only folders under data/ with a package.json are served."""
import argparse
import json
import os
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import decide
from .pipeline import run_package

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA = os.path.join(ROOT, "data")
PAGE = os.path.join(os.path.dirname(__file__), "webui", "index.html")


def packages():
    if not os.path.isdir(DATA):
        return []
    return sorted(d for d in os.listdir(DATA) if os.path.isfile(os.path.join(DATA, d, "package.json")))


def package_path(name):
    if name not in packages():
        raise ValueError("unknown package")
    return os.path.join(DATA, name)


def _findings(o, out):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "findings" and isinstance(v, list):
                for f in v:
                    if isinstance(f, dict) and "id" in f:
                        out.setdefault(f["id"], f)
            else:
                _findings(v, out)
    elif isinstance(o, list):
        for v in o:
            _findings(v, out)


def open_items(mem):
    """The handoff items, each with its claim and sources, and whether the approver must acknowledge it (same rule as decide.record)."""
    found = {}
    _findings(mem, found)
    out_vendors = set(mem.get("ineligible", {}))
    rows = []
    for i in mem.get("handoff_ids", []):
        f = found.get(i, {})
        rows.append({"id": i, "claim": f.get("claim", i), "status": f.get("status"), "sources": f.get("sources", []),
                     "reason": (f.get("handoff") or {}).get("reason"),
                     "needs_ack": i != "memo:approval" and not any(v in i for v in out_vendors)})
    return rows


def view(name):
    path = package_path(name)
    mem = run_package(path)
    log = os.path.join(path, "decisions.jsonl")
    return {"package": name, "packages": packages(), "memo": mem, "open_items": open_items(mem), "digest": decide.digest(mem),
            "log": decide.read_log(log), "log_check": decide.verify_log(log), "log_file": os.path.relpath(log, ROOT)}


def decision(body):
    path = package_path(body.get("package", ""))
    mem = run_package(path)
    try:
        e = decide.record(os.path.join(path, "decisions.jsonl"), mem, body.get("decision", ""), body.get("by", ""),
                          body.get("note", ""), body.get("ack", []))
    except ValueError as err:
        return 400, {"error": str(err)}
    return 200, {"entry": e}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/":
            with open(PAGE, "rb") as f:
                return self._send(200, f.read(), "text/html")
        if u.path == "/api/memo":
            q = parse_qs(u.query)
            name = (q.get("package") or [None])[0] or ("switchgear" if "switchgear" in packages() else (packages() or [""])[0])
            try:
                return self._send(200, view(name))
            except ValueError as e:
                return self._send(404, {"error": str(e)})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if urlparse(self.path).path != "/api/decide":
            return self._send(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(min(n, 100000)) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._send(400, {"error": "bad request"})
        try:
            code, out = decision(body)
        except ValueError as e:
            code, out = 400, {"error": str(e)}
        self._send(code, out)


def make_server(port=8765):
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m tradeline.web", description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args(argv)
    srv = make_server(a.port)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print("Tradeline memo viewer at", url, "(Ctrl+C to stop). No order is ever placed.")
    if not a.no_open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
