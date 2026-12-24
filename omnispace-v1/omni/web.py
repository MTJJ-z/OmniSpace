"""The simulator only serves a fixed local UI, session-scoped state and static fixtures."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import (
    ambient,
    ask_archive,
    bed_archive,
    budget_archive,
    casebook,
    cyd_archive,
    d2_archive,
    feedback_archive,
    lab,
    order_archive,
    room_archive,
    type_archive,
)
from .store import Gone, StaleRequest, Store, encode
from .world import COMPONENT, seed

BASE = Path(__file__).resolve().parents[1]
PUBLIC = BASE / "web"
SPATIAL = COMPONENT / "frontend/spatial"
LIBRARY = {
    "three.module.js",
    "GLTFLoader.js",
    "BufferGeometryUtils.js",
    "twin-scene.js",
    "residential-structure.js",
    "objects.js",
    "assets/mercado-type-a-p1-r4.glb",
    "THREE-LICENSE.txt",
}
PAGES = {"bedroom", "replay", "study", "lab"}
ARCHIVES = {
    "air": lab,
    "bed": bed_archive,
    "cyd": cyd_archive,
    "signals": ambient,
    "order": order_archive,
    "feedback": feedback_archive,
    "types": type_archive,
}
ARCHIVE_PATHS = tuple("/api/lab/" + k + "/" for k in ARCHIVES)


class Simulator(ThreadingHTTPServer):
    allow_reuse_address = True
    request_queue_size = 48

    def __init__(self, address, storage):
        super().__init__(address, Handler)
        self.storage = storage

    def service_actions(self):
        self.storage.tick()


def asset(path):
    if path.startswith("/spatial/") and path[9:] in LIBRARY:
        return SPATIAL / path[9:]
    if path in ("/", "/index.html"):
        return PUBLIC / "index.html"
    if path.startswith("/assets/"):
        name = path[8:]
        local = PUBLIC / name
        if (
            name
            and name == local.name
            and local.suffix in (".js", ".css", ".svg", ".webp", ".png", ".json", ".woff2")
        ):
            return local
    return None


def invalid_number(value):
    raise ValueError("无效的数值")


class Handler(BaseHTTPRequestHandler):
    server_version = "OmniSpaceLab/1"
    timeout = 10

    def log_message(self, format, *args):
        # Never record session keys, request headers or URL parameters.
        return

    def reply(self, status, body, content_type="application/json; charset=utf-8", *, download=False):
        if not isinstance(body, bytes):
            body = encode(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header(
            "Cache-Control", "no-store" if content_type.startswith("application/json") else "no-cache"
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; connect-src 'self' blob:; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; form-action 'none'",
        )
        if download:
            self.send_header("Content-Disposition", 'attachment; filename="omnispace-record.json"')
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def key(self):
        key = self.headers.get("X-Omni-Session", "")
        if len(key) != 43:
            raise Gone
        return key

    def request_body(self):
        if self.headers.get_content_type() != "application/json" or self.headers.get(
            "Transfer-Encoding"
        ):
            raise ValueError("请使用 JSON")
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 8192:
            raise ValueError("请求长度无效")
        try:
            data = json.loads(self.rfile.read(size), parse_constant=invalid_number)
        except (ValueError, RecursionError) as exc:
            raise ValueError("JSON 格式无效") from exc
        if not isinstance(data, dict):
            raise ValueError("请求格式错误")
        return data

    def _route(self):
        path = urlsplit(self.path).path
        db = self.server.storage
        if self.command == "POST":
            data = self.request_body()
            if path == "/api/new":
                return self.reply(201, {"session": db.create()})
            if path == "/api/d2/play":
                db.research(self.key())
                return self.reply(200, d2_archive.play(data))
            if path == "/api/asking/play":
                db.research(self.key())
                return self.reply(200, ask_archive.play(data))
            if path == "/api/export":
                if (
                    set(data) != {"screen", "revision"}
                    or data["screen"] not in ("bedroom", "replay")
                    or type(data["revision"]) is not int
                ):
                    raise ValueError("请按当前场景和版本导出")
                return self.reply(200, db.export(self.key(), **data), download=True)
            if path == "/api/action":
                if set(data) != {"screen", "revision", "action", "payload"} or not isinstance(
                    data["payload"], dict
                ):
                    raise ValueError("操作格式无效")
                if not isinstance(data["screen"], str) or data["screen"] not in PAGES:
                    raise ValueError("页面无效")
                return self.reply(200, db.perform(self.key(), **data))
        else:
            if path == "/api/health":
                return self.reply(200, {"app": "OmniSpace", "isolated": True, "transport": "virtual"})
            if path == "/api/model":
                return self.reply(200, seed())
            if path in ("/api/graph", "/api/watch-graph"):
                return self.reply(200, db.read(self.key(), path[5:]))
            if path == "/api/rooms" or path.startswith("/api/rooms/"):
                db.research(self.key())
                return self.reply(200, room_archive.ACTIVE.route(path.split("/")[3:]))
            if path.startswith("/api/budget/"):
                db.research(self.key())
                return self.reply(200, budget_archive.route(path.split("/")[3:]))
            if path == "/api/d2" or path.startswith("/api/d2/"):
                db.research(self.key())
                return self.reply(200, d2_archive.route(path.split("/")[3:]))
            if path == "/api/asking":
                db.research(self.key())
                return self.reply(200, ask_archive.archive("study"))
            if path == "/api/lab/moves":
                db.research(self.key())
                return self.reply(200, cyd_archive.moves())
            if path.startswith(ARCHIVE_PATHS):
                db.research(self.key())
                parts = path.split("/")
                if len(parts) != 6 or not parts[5].isascii() or not parts[5].isdecimal():
                    raise ValueError("回放位置无效")
                source = ARCHIVES[parts[3]]
                return self.reply(200, source.inspect(parts[4], int(parts[5])))
            if path.startswith("/api/cases/"):
                db.research(self.key())
                parts = path.split("/")
                if len(parts) != 5 or parts[4] not in {str(i) for i in range(len(casebook.CUTS))}:
                    raise ValueError("回放位置无效")
                return self.reply(200, casebook.inspect(parts[3], int(parts[4])))
            if path == "/api/revision":
                # A delayed download may have left the server before the
                # selected member changed. Recheck without re-reading content.
                _, revision = db.research(self.key())
                return self.reply(200, {"revision": revision})
            if path == "/api/record":
                return self.reply(200, db.export(self.key(), screen="bedroom"), download=True)
            if path.startswith("/api/") and path[5:] in PAGES:
                return self.reply(200, db.read(self.key(), path[5:]))
            file = asset(path)
            if file and file.is_file():
                mime = {".js": "text/javascript", ".glb": "model/gltf-binary"}.get(file.suffix)
                mime = mime or mimetypes.guess_type(str(file))[0] or "application/octet-stream"
                if mime.startswith("text/"):
                    mime += "; charset=utf-8"
                return self.reply(200, file.read_bytes(), mime)
        self.reply(404, {"error": "无此资源"})

    def handle_app(self):
        try:
            self._route()
        except Gone:
            self.reply(410, {"error": "本地记录不存在或已清除"})
        except StaleRequest:
            self.reply(409, {"error": "场景已有更新，请核对最新状态"})
        except ValueError as exc:
            self.reply(400, {"error": str(exc)[:100]})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return

    do_GET = do_HEAD = do_POST = handle_app


def main():
    parser = argparse.ArgumentParser(description="OmniSpace · 仅在隔离环境中使用")
    parser.add_argument("--host", default="127.0.0.1", choices=("127.0.0.1", "0.0.0.0"))
    parser.add_argument("--port", default=3000, type=int)
    parser.add_argument("--db", type=Path, default=BASE / ".local" / "sessions.sqlite3")
    args = parser.parse_args()
    if os.name == "posix":
        os.umask(0o077)
    with Simulator((args.host, args.port), Store(args.db)) as app:
        print(f"OmniSpace · http://127.0.0.1:{app.server_port}/ · 隔离仿真，Ctrl+C 退出", flush=True)
        try:
            app.serve_forever(poll_interval=0.4)
        except KeyboardInterrupt:
            pass
