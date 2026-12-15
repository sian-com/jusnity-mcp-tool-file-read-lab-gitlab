#!/usr/bin/env python3
"""架空のコードホスティング役（モック）。127.0.0.1 の演習環境専用。

教材用に自作した最小の API だけを持つ（実在のサービスの API ではない）。
- GET  /health                              : このモックの識別子
- GET  /api/projects                        : 架空のプロジェクトの一覧（Bearer の架空トークンが必要）
- POST /api/projects/<id>/uploads           : 添付ファイルの登録（Bearer の架空トークンが必要）
- GET  /api/uploads                         : 登録された添付ファイルの一覧（検証用。Bearer の架空トークンが必要）
- GET  /uploads/<id>/<key>/<filename>       : 添付ファイルの取得（架空のプロジェクトは公開の設定、という教材用の単純化）

データはメモリの中だけに置き、コンテナを止めると消える。
"""
import base64
import hmac
import json
import os
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

SERVICE = "jusnity-lab-codehost"
SEED = "codehost-v1"
HOST = os.environ.get("HOST") or "0.0.0.0"
PORT = int(os.environ.get("PORT") or "8081")
TOKEN = os.environ.get("CODEHOST_TOKEN") or ""
MAX_BODY = 2_000_000

PROJECTS = [
    {"id": 1, "path": "demo-team/handbook", "name": "架空の運用手順書", "visibility": "public"},
    {"id": 2, "path": "demo-team/release-notes", "name": "架空のリリースノート", "visibility": "public"},
]
UPLOADS: list[dict] = []
LOCK = threading.Lock()
SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]")


def safe_filename(name: str) -> str:
    base = SAFE_NAME.sub("_", os.path.basename(name or ""))[:80].strip(".")
    return base or "upload.md"


class Handler(BaseHTTPRequestHandler):
    server_version = "jusnity-lab-codehost/1.0"

    def log_message(self, fmt, *args):  # 要求の行だけを残す（ヘッダーは出さない）
        print(f"[codehost] {self.command} {urlsplit(self.path).path} -> {args[1] if len(args) > 1 else ''}", flush=True)

    def send_json(self, status: int, obj) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def authorized(self) -> bool:
        got = self.headers.get("Authorization", "")
        if not TOKEN or not got.startswith("Bearer "):
            return False
        return hmac.compare_digest(got[len("Bearer "):].encode("utf-8"), TOKEN.encode("utf-8"))

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/health":
            return self.send_json(200, {"service": SERVICE, "seed": SEED})
        if path == "/api/projects":
            if not self.authorized():
                return self.send_json(401, {"error": "unauthorized"})
            return self.send_json(200, PROJECTS)
        if path == "/api/uploads":
            if not self.authorized():
                return self.send_json(401, {"error": "unauthorized"})
            with LOCK:
                items = [dict(u) for u in UPLOADS]
            for u in items:
                u["content_b64"] = base64.b64encode(u.pop("content")).decode("ascii")
            return self.send_json(200, items)
        m = re.fullmatch(r"/uploads/(\d+)/([0-9a-f]{32})/([^/]+)", path)
        if m:
            pid, key, name = int(m.group(1)), m.group(2), unquote(m.group(3))
            with LOCK:
                hit = next((u for u in UPLOADS if u["project_id"] == pid and u["key"] == key and u["filename"] == name), None)
            if hit is None:
                return self.send_json(404, {"error": "not found"})
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(hit["content"])))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(hit["content"])
            return None
        return self.send_json(404, {"error": "not found"})

    def do_POST(self):
        path = urlsplit(self.path).path
        m = re.fullmatch(r"/api/projects/(\d+)/uploads", path)
        if not m:
            return self.send_json(404, {"error": "not found"})
        if not self.authorized():
            return self.send_json(401, {"error": "unauthorized"})
        pid = int(m.group(1))
        if not any(p["id"] == pid for p in PROJECTS):
            return self.send_json(404, {"error": "project not found"})
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            return self.send_json(413, {"error": "body too large or empty"})
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            content = base64.b64decode(body["content_b64"], validate=True)
        except (ValueError, KeyError, TypeError):
            return self.send_json(400, {"error": "invalid upload"})
        name = safe_filename(str(body.get("filename") or ""))
        key = secrets.token_hex(16)
        with LOCK:
            UPLOADS.append({"project_id": pid, "key": key, "filename": name, "content": content})
        url = f"/uploads/{pid}/{key}/{name}"
        return self.send_json(201, {"url": url, "markdown": f"[{name}]({url})"})


def main() -> None:
    if not TOKEN:
        raise SystemExit("CODEHOST_TOKEN is required")
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    print(f"[codehost] listening on {HOST}:{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
