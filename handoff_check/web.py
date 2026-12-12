"""Local-only experiment viewer and standalone HTML renderer."""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .bench import run_benchmark

ASSETS = Path(__file__).with_name("static")
PORT = 8842
NAME = "Handoff Check"


TRANSFER = ASSETS / "transfer.json"
FIELD = ASSETS / "field.json"


def frozen_transfer(path=None):
    """Keep the optional model snapshot separate from the local replay result."""
    try:
        raw = json.loads((path or TRANSFER).read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict) or not isinstance(raw.get("results"), list):
            return None
        if not isinstance(raw.get("calls", []), list):
            return None
        json.dumps(raw, allow_nan=False)
        return raw
    except (OSError, ValueError, RecursionError):
        return None


def render(data, live=False):
    def source(name):
        return (ASSETS / name).read_text(encoding="utf-8")

    def encode(obj):
        return json.dumps(obj, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")

    css = "\n".join(map(source, ("style.css", "transfer.css", "field.css")))
    js = "\n".join(map(source, ("transfer.js", "field.js", "app.js")))
    page = source("index.html").replace("/*CSS*/", css).replace("/*JS*/", js)
    page = page.replace("@LIVE@", "true" if live else "false")
    # Substitute placeholders once so an identical string in either payload stays literal.
    sections = (("REPORT", data), ("TRANSFER", frozen_transfer()),
                ("PROSE", frozen_transfer(ASSETS / "prose.json")), ("FIELD", frozen_transfer(FIELD)))
    parts = []
    for key, payload in sections:
        before, page = page.split(f"/*{key}*/", 1)
        parts.extend((before, encode(payload)))
    return "".join(parts) + page


def custom(body):
    from tempfile import TemporaryDirectory
    from .demo import resume, seed
    from .core import Workspace
    units = body.get("units", 180)
    if type(units) is not int or not 1 <= units <= 99999:
        raise ValueError("销量应为 1 到 99999 的整数")
    with TemporaryDirectory(prefix="handoff-live-") as tmp:
        previous = seed(tmp, appendix=True)
        base = previous.read("D").decode()
        handover = Workspace(tmp)
        if units != 160:
            handover.file("sales.json").write_text(json.dumps([units]), encoding="utf-8")
        if body.get("yuan"):
            handover.revise("B", {"kind":"revenue", "unit":"元"})
        if body.get("cancel"):
            handover.cancel("C")
        if body.get("missing"):
            b = next(t for t in handover.plan() if t["id"] == "B")
            handover.file(b["receipt"]["path"]).rename(handover.file("archived-B.txt"))
        ws = Workspace(tmp)
        outcomes = resume(ws)
        return {"before": base, "after": ws.read("D").decode(),
                "steps": [{"id": item["id"], "title": item["title"],
                           "action": item["action"], "reason": item["reason"],
                           "content": value.decode() if value else None}
                          for item, value in outcomes]}


def make_server(port=PORT):
    lock = threading.Lock()
    initial = run_benchmark()

    class Local(BaseHTTPRequestHandler):
        def send(self, status, body, mime="application/json"):
            payload = body.encode("utf-8") if isinstance(body, str) else json.dumps(
                body, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            path = self.path.partition("?")[0]
            if path == "/":
                self.send(200, render(self.server.latest, live=True), "text/html")
            elif path == "/api/results":
                self.send(200, self.server.latest)
            elif path == "/favicon.ico":
                self.send(204, "")
            else:
                self.send(404, {"error": "未找到该页面"})

        def do_POST(self):
            if self.path not in ("/api/run", "/api/custom"):
                return self.send(404, {"error": "无此实验"})
            if self.headers.get("X-Experiment") != "local":
                return self.send(400, {"error": "请从本机实验页操作"})
            if not lock.acquire(blocking=False):
                return self.send(409, {"error": "有实验正在运行，请稍后再试"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 <= size <= 512000:
                    raise ValueError("请求过大")
                body = json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("输入应为 JSON 对象")
                if self.path == "/api/run":
                    self.server.latest = run_benchmark()
                    result = self.server.latest
                else:
                    result = custom(body)
                self.send(200, result)
            except (TypeError, ValueError, OverflowError, RecursionError) as exc:
                self.send(400, {"error": str(exc)})
            except Exception as exc:
                self.send(500, {"error": f"运行失败 · {exc}"})
            finally:
                lock.release()

    server = ThreadingHTTPServer(("127.0.0.1", port), Local)
    server.latest = initial
    return server


def serve_local(port=PORT):
    with make_server(port) as httpd:
        print(f"{NAME}  http://127.0.0.1:{httpd.server_port}/", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    p = argparse.ArgumentParser(description=NAME)
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--export", type=Path, help="导出单文件 HTML 后退出")
    a = p.parse_args()
    if a.export:
        data = run_benchmark()
        a.export.parent.mkdir(parents=True, exist_ok=True)
        with a.export.open("x", encoding="utf-8") as f:
            f.write(render(data))
        print(a.export)
    else:
        serve_local(a.port)


if __name__ == "__main__":
    main()
