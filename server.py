"""Neon Studio Server — 100% Python Standard Library + Native FFmpeg."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
from urllib.parse import urlparse

import engine
from database import StudioDB
from mcp_auth_and_upload import save_streamed_media_upload, verify_mcp_bearer_token
from mcp_server import TOOLS, execute_tool, handle_mcp

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_INDEX = BASE_DIR / "frontend" / "index.html"


def make_handler(db: StudioDB):
    class Handler(BaseHTTPRequestHandler):
        def _json(self, obj, code: int = 200):
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Mcp-Session-Id")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.end_headers()
            self.wfile.write(raw)

        def _file(self, path: Path):
            if not path.is_file():
                return self._json({"error": "File not found"}, 404)
            mime = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            raw = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(raw)

        def _base_url(self) -> str:
            proto = self.headers.get("X-Forwarded-Proto", "http")
            host = self.headers.get("Host", "localhost:8000")
            return f"{proto}://{host}"

        def _body(self):
            n = int(self.headers.get("Content-Length", "0") or "0")
            return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

        def do_OPTIONS(self):
            self._json({})

        def do_GET(self):
            path = urlparse(self.path).path.rstrip("/") or "/"
            if path == "/":
                return self._file(FRONTEND_INDEX)
            if path == "/health":
                return self._json({"status": "ok", "mcp": "/mcp", "tools": len(TOOLS), "ffmpeg": engine.check_ffmpeg()})
            if path.startswith("/outputs/"):
                return self._file(engine.OUTPUTS_DIR / Path(path).name)
            if path == "/api/projects":
                return self._json(db.list_projects())
            if path.startswith("/api/projects/"):
                parts = path.split("/")
                pid = parts[3]
                if len(parts) == 5 and parts[4] == "revisions":
                    return self._json(db.list_revisions(pid))
                doc = db.get_project(pid)
                return self._json(doc) if doc else self._json({"error": "Not found"}, 404)
            self._json({"error": "Not found"}, 404)

        def do_POST(self):
            path = urlparse(self.path).path.rstrip("/") or "/"
            if path == "/api/upload":
                try:
                    n = int(self.headers.get("Content-Length", "0") or "0")
                    return self._json(save_streamed_media_upload(self.path, self.rfile, n, engine.MEDIA_DIR), 201)
                except ValueError as exc:
                    return self._json({"error": str(exc)}, 400)
            body = self._body()
            if path == "/mcp":
                ok, msg = verify_mcp_bearer_token(self.headers)
                if not ok:
                    return self._json({"error": msg}, 401)
                return self._json(handle_mcp(db, body, self._base_url()))
            if path == "/api/projects":
                return self._json(db.create_project(body.get("name", "Untitled"), body.get("aspect_ratio", "9:16")), 201)
            if path.startswith("/api/projects/") and path.endswith("/undo"):
                return self._json(db.undo(path.split("/")[3]))
            if path.startswith("/api/projects/") and path.endswith("/render"):
                pid = path.split("/")[3]
                return self._json(execute_tool(db, "render_final_video", {"project_id": pid}, self._base_url()))
            self._json({"error": "Not found"}, 404)

        def log_message(self, fmt, *args):
            if os.environ.get("STUDIO_QUIET") != "1":
                super().log_message(fmt, *args)

    return Handler


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    httpd = ThreadingHTTPServer(("0.0.0.0", port), make_handler(StudioDB()))
    print(f"Neon Studio running at http://0.0.0.0:{port}  (MCP: /mcp)")
    httpd.serve_forever()
