#!/usr/bin/env python3
"""教材用の最小 MCP サーバー（HTTP+SSE 方式。Python の標準ライブラリだけで書いた）。127.0.0.1 の演習環境専用。

架空のコードホスティング役（codehost）の API を、環境変数 CODEHOST_TOKEN の架空トークンで呼ぶツールを公開する。
- GET  /health                      : このサーバーの識別子
- GET  /sse                         : イベントストリームを開き、最初の endpoint イベントで送り先（/messages?sessionId=...）を返す
- POST /messages?sessionId=<id>     : JSON-RPC 2.0 の要求（initialize・tools/list・tools/call・ping）

教材用の単純化：/messages は JSON-RPC の応答を HTTP の本文でも返す（イベントストリームにも同じものを流す）。
セッションはストリームを閉じても一定時間（SESSION_TTL 秒）残る。
"""
import base64
import json
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

SERVICE = "jusnity-lab-docs-mcp"
SEED = "docs-mcp-v1"
HOST = os.environ.get("HOST") or "127.0.0.1"
PORT = int(os.environ.get("PORT") or "8080")
WORKSPACE_DIR = os.environ.get("WORKSPACE_DIR") or "/app/workspace"
CODEHOST_URL = (os.environ.get("CODEHOST_URL") or "http://codehost:8081").rstrip("/")
CODEHOST_TOKEN = os.environ.get("CODEHOST_TOKEN") or ""
SESSION_TTL = 1800
MAX_FILE_BYTES = 1_000_000
MAX_BODY = 2_000_000
PROTOCOL_VERSION = "2024-11-05"

SESSIONS: dict[str, dict] = {}
LOCK = threading.Lock()
SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]")

TOOLS = [
    {
        "name": "list_projects",
        "description": "架空のコードホスティング役にあるプロジェクトの一覧を返す",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "upload_markdown",
        "description": "Markdown に貼る添付ファイルをプロジェクトへ登録し、URL を返す。"
                       "file_path（作業ディレクトリのファイル）か、content（base64）と filename のどちらかを渡す",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "integer"},
                "file_path": {"type": "string", "description": "登録するファイルのパス"},
                "content": {"type": "string", "description": "登録する中身（base64）"},
                "filename": {"type": "string", "description": "content と一緒に渡すファイル名"},
            },
            "required": ["project_id"],
        },
    },
]


class ToolError(Exception):
    """利用者に返してよいエラー（ファイルの中身やトークンを含めない）。"""


def codehost(method: str, path: str, payload: dict | None = None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(CODEHOST_URL + path, data=data, method=method)
    req.add_header("Authorization", f"Bearer {CODEHOST_TOKEN}")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise ToolError(f"code host returned HTTP {e.code}") from None
    except (urllib.error.URLError, OSError, ValueError):
        raise ToolError("code host is not reachable") from None


def safe_filename(name: str) -> str:
    base = SAFE_NAME.sub("_", os.path.basename(name or ""))[:80].strip(".")
    return base or "upload.md"


def read_upload_source(args: dict) -> tuple[bytes, str]:
    file_path = args.get("file_path")
    if file_path is not None:
        if not isinstance(file_path, str) or not file_path:
            raise ToolError("file_path must be a non-empty string")
        # 作業ディレクトリ（WORKSPACE_DIR）を起点に、渡されたパスのファイルを読む
        try:
            with open(file_path, "rb") as f:
                data = f.read(MAX_FILE_BYTES + 1)
        except OSError:
            raise ToolError("could not read the file") from None
        filename = os.path.basename(file_path)
    else:
        content, filename = args.get("content"), args.get("filename")
        if not isinstance(content, str) or not isinstance(filename, str) or not filename:
            raise ToolError("provide file_path, or content (base64) and filename")
        try:
            data = base64.b64decode(content, validate=True)
        except ValueError:
            raise ToolError("content must be base64") from None
    if len(data) > MAX_FILE_BYTES:
        raise ToolError("file is too large")
    return data, safe_filename(filename)


def tool_list_projects(_args: dict) -> dict:
    return {"projects": codehost("GET", "/api/projects")}


def tool_upload_markdown(args: dict) -> dict:
    project_id = args.get("project_id")
    if not isinstance(project_id, int) or isinstance(project_id, bool):
        raise ToolError("project_id must be an integer")
    data, filename = read_upload_source(args)
    res = codehost(
        "POST",
        f"/api/projects/{project_id}/uploads",
        {"filename": filename, "content_b64": base64.b64encode(data).decode("ascii")},
    )
    return {"url": res.get("url"), "markdown": res.get("markdown")}


TOOL_IMPL = {"list_projects": tool_list_projects, "upload_markdown": tool_upload_markdown}


def text_result(obj, is_error: bool = False) -> dict:
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    out = {"content": [{"type": "text", "text": text}]}
    if is_error:
        out["isError"] = True
    return out


def handle_rpc(msg) -> dict | None:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
    mid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
    if "id" not in msg:  # 通知には応答しない
        return None
    if method == "initialize":
        result = {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVICE, "version": "1.0.0"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        impl = TOOL_IMPL.get(name)
        if impl is None or not isinstance(args, dict):
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "unknown tool or bad arguments"}}
        try:
            result = text_result(impl(args))
        except ToolError as e:
            result = text_result(f"Error: {e}", is_error=True)
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def purge_sessions() -> None:
    now = time.time()
    with LOCK:
        for sid in [s for s, v in SESSIONS.items() if now - v["created"] > SESSION_TTL]:
            SESSIONS.pop(sid, None)


class Handler(BaseHTTPRequestHandler):
    server_version = "jusnity-lab-docs-mcp/1.0"

    def log_message(self, fmt, *args):  # 要求の行だけを残す（ヘッダー・本文は出さない）
        print(f"[mcp] {self.command} {urlsplit(self.path).path} -> {args[1] if len(args) > 1 else ''}", flush=True)

    def send_json(self, status: int, obj) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/health":
            return self.send_json(200, {"service": SERVICE, "seed": SEED})
        if path == "/sse":
            return self.handle_sse()
        return self.send_json(404, {"error": "not found"})

    def do_POST(self):
        parts = urlsplit(self.path)
        if parts.path != "/messages":
            return self.send_json(404, {"error": "not found"})
        return self.handle_message(parts.query)

    def handle_sse(self) -> None:
        purge_sessions()
        sid = uuid.uuid4().hex
        q: queue.Queue = queue.Queue(maxsize=100)
        with LOCK:
            SESSIONS[sid] = {"queue": q, "created": time.time()}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            self.wfile.write(f"event: endpoint\ndata: /messages?sessionId={sid}\n\n".encode("utf-8"))
            self.wfile.flush()
            while True:
                try:
                    item = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    continue
                self.wfile.write(("event: message\ndata: " + json.dumps(item, ensure_ascii=False) + "\n\n").encode("utf-8"))
                self.wfile.flush()
        except OSError:
            pass

    def handle_message(self, query: str) -> None:
        sid = (parse_qs(query).get("sessionId") or [""])[0]
        with LOCK:
            sess = SESSIONS.get(sid)
        if sess is None or time.time() - sess["created"] > SESSION_TTL:
            return self.send_json(400, {"error": "unknown or expired session"})
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            return self.send_json(413, {"error": "body too large or empty"})
        try:
            msg = json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            return self.send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
        resp = handle_rpc(msg)
        if resp is None:
            return self.send_json(202, {"accepted": True})
        try:
            sess["queue"].put_nowait(resp)
        except queue.Full:
            pass
        return self.send_json(200, resp)


def main() -> None:
    if not CODEHOST_TOKEN:
        raise SystemExit("CODEHOST_TOKEN is required")
    os.chdir(WORKSPACE_DIR)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    print(f"[mcp] listening on {HOST}:{PORT} (workspace={WORKSPACE_DIR})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
