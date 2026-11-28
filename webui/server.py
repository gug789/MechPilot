"""Local closed-loop workbench: stdlib HTTP server wrapping orchestrator.pipeline.

Desktop legs (SolidWorks COM / AutoCAD accoreconsole / Ansys MAPDL / CalculiX) only run
on this machine, so the live loop is served locally, not from cloud hosting.
"""

import json
import re
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from orchestrator.pipeline import run as pipeline_run  # noqa: E402

RUNS = {}
LOCK = threading.Lock()
TAG_RE = re.compile(r"^[A-Za-z0-9_\-]+$")


def start_run(text, legs):
    with LOCK:
        if any(r["state"] == "running" for r in RUNS.values()):
            return None, "busy: another closed-loop run is in progress"
        tag = time.strftime("web_%Y%m%d_%H%M%S")
        RUNS[tag] = {"state": "running", "started": time.time(), "text": text,
                     "legs": legs}

    def worker():
        try:
            res = pipeline_run(text, tag=tag, legs=legs)
            with LOCK:
                RUNS[tag].update(state="done", result=res)
        except Exception as e:
            with LOCK:
                RUNS[tag].update(state="error",
                                 error=f"{type(e).__name__}: {e}",
                                 trace=traceback.format_exc()[-2000:])

    threading.Thread(target=worker, daemon=True).start()
    return tag, None


def read_stages(tag):
    p = ROOT / "runs" / f"loop_{tag}" / "loop_log.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def run_dir(tag):
    if not TAG_RE.match(tag or ""):
        return None
    base = (ROOT / "runs" / f"loop_{tag}").resolve()
    return base if base.is_dir() else None


def list_runs():
    items = []
    for d in (ROOT / "runs").glob("loop_*"):
        mf = d / "manifest.json"
        if not mf.exists():
            continue
        try:
            m = json.loads(mf.read_text(encoding="utf-8"))
        except ValueError:
            continue
        items.append({"tag": d.name[5:], "status": m.get("status"),
                      "family": m.get("family"), "mtime": mf.stat().st_mtime,
                      "n_files": len(m.get("files", {}))})
    items.sort(key=lambda x: -x["mtime"])
    return items[:30]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(
            body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            self._send(200, (ROOT / "webui" / "index.html").read_bytes(),
                       "text/html; charset=utf-8")
        elif u.path == "/api/runs":
            self._send(200, {"runs": list_runs()})
        elif u.path == "/api/status":
            tag = (q.get("tag") or [""])[0]
            with LOCK:
                r = dict(RUNS.get(tag, {}))
            stages = read_stages(tag)
            body = {"tag": tag, "state": r.get("state", "unknown"),
                    "text": r.get("text"), "stages": stages,
                    "error": r.get("error"), "trace": r.get("trace")}
            if r.get("state") == "done":
                res = r["result"]
                body["result"] = {k: res.get(k) for k in
                                  ("status", "params", "verdicts", "fem",
                                   "files", "limitations", "manifest")}
            else:
                d = run_dir(tag)
                mf = d / "manifest.json" if d else None
                if mf and mf.exists():
                    body["manifest"] = json.loads(mf.read_text(encoding="utf-8"))
            self._send(200, body)
        elif u.path == "/api/manifest":
            tag = (q.get("tag") or [""])[0]
            d = run_dir(tag)
            mf = d / "manifest.json" if d else None
            if mf and mf.exists():
                self._send(200, json.loads(mf.read_text(encoding="utf-8")))
            else:
                self._send(404, {"error": "no manifest"})
        elif u.path.startswith("/dl/"):
            parts = unquote(u.path[4:]).split("/", 1)
            if len(parts) != 2:
                return self._send(400, {"error": "bad path"})
            tag, rel = parts
            base = run_dir(tag)
            if base is None:
                return self._send(404, {"error": "no run"})
            target = (base / rel).resolve()
            if not target.is_relative_to(base) or not target.is_file():
                return self._send(404, {"error": "no file"})
            ctype = ("model/step" if target.suffix == ".step" else
                     "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(target.stat().st_size))
            self.send_header("Content-Disposition",
                             f'attachment; filename="{target.name}"')
            self.end_headers()
            self.wfile.write(target.read_bytes())
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        u = urlparse(self.path)
        if u.path != "/api/run":
            return self._send(404, {"error": "not found"})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._send(400, {"error": "bad json"})
        text = (req.get("text") or "").strip()
        if not text:
            return self._send(400, {"error": "empty text"})
        tag, err = start_run(text, bool(req.get("legs", True)))
        if err:
            return self._send(409, {"error": err})
        self._send(200, {"tag": tag})


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"MechPilot workbench: http://127.0.0.1:{port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()