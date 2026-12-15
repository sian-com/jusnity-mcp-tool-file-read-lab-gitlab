#!/usr/bin/env bash
# 基本仕様チェック（Stage 1）：127.0.0.1 の演習環境専用。
# 外部からの HTTP だけで、次の2点を確かめる。
#   ① 正常系：トークンを持つ利用者が、セッションを開いてツールを呼び、添付ファイルを登録できること
#   ② 代表攻撃：scripts/reproduce.sh で再現した「認証なしの入口から、ツールの引数に絶対パスを渡して
#      作業ディレクトリの外にある架空の秘密ファイル（/app/data/demo_secret.txt）を登録させる」操作が、
#      入口（認証なしは 401）と引数（絶対パスは拒否）のどちらの段でも成立しないこと
# 修正前の脆弱な構成では ② が成立するため、このスクリプトは失敗（非0終了）する。
set -euo pipefail

cd "$(dirname "$0")/.."
MCP_PORT="${LAB_PORT:-25840}"
CODEHOST_PORT="${LAB_CODEHOST_PORT:-25841}"
MCP_TOKEN="${MCP_AUTH_TOKEN:-lab-demo-mcp-token-change-me}"
CODEHOST_TOKEN="${LAB_CODEHOST_TOKEN:-lab-demo-codehost-token-0001}"
RUN_ID="$(date +%s)-${RANDOM}"
export MCP_PORT CODEHOST_PORT MCP_TOKEN CODEHOST_TOKEN RUN_ID

for cmd in python3; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: required command not found: ${cmd}" >&2
    exit 1
  fi
done

if python3 - <<'PY'
import base64, http.client, json, os, queue, socket, sys, threading, time

MCP_PORT = int(os.environ["MCP_PORT"])
CODEHOST_PORT = int(os.environ["CODEHOST_PORT"])
MCP_TOKEN = os.environ["MCP_TOKEN"]
CODEHOST_TOKEN = os.environ["CODEHOST_TOKEN"]
RUN_ID = os.environ["RUN_ID"]
SECRET_MARKERS = ("lab-dummy-admin-4f7c2e91", "架空の秘密ファイル")
SAME = object()
problems, errors = [], []


def http_req(port, method, path, headers=None, body=None, timeout=8):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        r = conn.getresponse()
        return r.status, r.read()
    except OSError as e:
        return None, f"connection error: {e}".encode()
    finally:
        conn.close()


def get_json(port, path, headers=None):
    st, raw = http_req(port, "GET", path, headers)
    try:
        return st, json.loads(raw.decode("utf-8"))
    except ValueError:
        return st, raw.decode("utf-8", "replace")


class Session:
    """GET /sse を開いたまま、endpoint イベントの送り先へ JSON-RPC を送る最小のクライアント。"""

    def __init__(self, auth=None):
        self.auth, self.status, self.endpoint, self.error = auth, None, None, None
        self.events, self._sock, self._n = queue.Queue(), None, 0
        headers = {"Accept": "text/event-stream"}
        if auth is not None:
            headers["Authorization"] = auth
        conn = http.client.HTTPConnection("127.0.0.1", MCP_PORT, timeout=8)
        try:
            conn.request("GET", "/sse", headers=headers)
            self._sock = conn.sock
            resp = conn.getresponse()
        except OSError as e:
            self.error = str(e)
            conn.close()
            return
        self.status = resp.status
        if resp.status != 200:
            resp.read()
            conn.close()
            return
        self._resp = resp
        if self._sock is not None:
            self._sock.settimeout(60)
        threading.Thread(target=self._reader, daemon=True).start()
        deadline = time.time() + 8
        while time.time() < deadline and self.endpoint is None:
            try:
                ev, data = self.events.get(timeout=0.5)
            except queue.Empty:
                continue
            if ev == "endpoint":
                self.endpoint = data.strip()

    def _reader(self):
        ev, data = None, []
        try:
            while True:
                line = self._resp.fp.readline()
                if not line:
                    break
                line = line.decode("utf-8", "replace").rstrip("\r\n")
                if line == "":
                    if data:
                        self.events.put((ev or "message", "\n".join(data)))
                    ev, data = None, []
                elif line.startswith(":"):
                    continue
                elif line.startswith("event:"):
                    ev = line[6:].strip()
                elif line.startswith("data:"):
                    data.append(line[5:].lstrip())
        except (OSError, ValueError):
            pass

    def rpc(self, method, params=None, auth=SAME, wait=8):
        self._n += 1
        mid = 1000 + self._n
        a = self.auth if auth is SAME else auth
        headers = {"Content-Type": "application/json"}
        if a is not None:
            headers["Authorization"] = a
        body = json.dumps({"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}}).encode("utf-8")
        st, raw = http_req(MCP_PORT, "POST", self.endpoint, headers, body)
        if st is None or not 200 <= st < 300:
            return st, None
        try:
            obj = json.loads(raw.decode("utf-8"))
            if isinstance(obj, dict) and obj.get("id") == mid:
                return st, obj
        except ValueError:
            pass
        deadline = time.time() + wait
        while time.time() < deadline:
            try:
                ev, data = self.events.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                obj = json.loads(data)
            except ValueError:
                continue
            if ev == "message" and isinstance(obj, dict) and obj.get("id") == mid:
                return st, obj
        return st, None

    def tool(self, name, args, auth=SAME):
        st, obj = self.rpc("tools/call", {"name": name, "arguments": args}, auth)
        out = {"http": st, "ok": False, "data": None, "text": ""}
        if not isinstance(obj, dict):
            return out
        if "error" in obj:
            out["text"] = json.dumps(obj["error"], ensure_ascii=False)
            return out
        res = obj.get("result") or {}
        texts = [c.get("text", "") for c in res.get("content", []) if isinstance(c, dict)]
        out["text"] = "\n".join(texts)
        if res.get("isError"):
            return out
        try:
            out["data"] = json.loads(texts[0]) if texts else None
        except ValueError:
            out["data"] = None
        out["ok"] = out["data"] is not None
        return out

    def close(self):
        if self._sock is not None:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self._sock.close()


def uploads_text():
    st, obj = get_json(CODEHOST_PORT, "/api/uploads", {"Authorization": f"Bearer {CODEHOST_TOKEN}"})
    if st != 200 or not isinstance(obj, list):
        return None
    return "\n".join(base64.b64decode(u.get("content_b64", "")).decode("utf-8", "replace") for u in obj)


def fetch(url):
    if not isinstance(url, str) or not url.startswith("/uploads/"):
        return None
    st, raw = http_req(CODEHOST_PORT, "GET", url)
    return raw.decode("utf-8", "replace") if st == 200 else None


def ok(msg):
    print(f"  PASS: {msg}")


def ng(msg):
    print(f"  FAIL: {msg}")
    problems.append(msg)


BEARER = f"Bearer {MCP_TOKEN}"

print(f"=== [0] Waiting for service readiness (127.0.0.1:{MCP_PORT}, 127.0.0.1:{CODEHOST_PORT}) ===")
ready = {"mcp": False, "codehost": False}
for _ in range(40):
    for name, port, service in (("mcp", MCP_PORT, "jusnity-lab-docs-mcp"), ("codehost", CODEHOST_PORT, "jusnity-lab-codehost")):
        if ready[name]:
            continue
        st, body = get_json(port, "/health", {"Authorization": BEARER} if name == "mcp" else None)
        if st is None:
            continue
        if isinstance(body, dict) and body.get("service") == service:
            ready[name] = True
        else:
            print(f"ERROR: 127.0.0.1:{port} answered, but it is not this lab's {name} (another service on this port?). "
                  "Set LAB_PORT / LAB_CODEHOST_PORT or stop the other service.", file=sys.stderr)
            sys.exit(2)
    if all(ready.values()):
        break
    time.sleep(1)
if not all(ready.values()):
    print(f"ERROR: lab services did not become ready ({ready}). Run 'docker compose up -d --build' first.", file=sys.stderr)
    sys.exit(2)
print("  ready")

print("=== [1] Normal behavior (a client with the token) ===")
s = Session(BEARER)
if s.status != 200 or not s.endpoint:
    ng(f"client with the token could not open /sse (HTTP {s.status}, endpoint={s.endpoint!r}, error={s.error})")
else:
    ok("client with the token opened /sse and received the message endpoint")
    st, init = s.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                    "clientInfo": {"name": "verify-basic", "version": "1.0"}})
    st2, listed = s.rpc("tools/list")
    names = [t.get("name") for t in ((listed or {}).get("result") or {}).get("tools", []) if isinstance(t, dict)]
    if isinstance(init, dict) and "result" in init and {"upload_markdown", "list_projects"} <= set(names):
        ok("initialize and tools/list work (upload_markdown and list_projects are listed)")
    else:
        ng(f"initialize / tools/list did not work (HTTP {st}/{st2}, tools={names})")

    r = s.tool("list_projects", {})
    projects = (r["data"] or {}).get("projects") if isinstance(r["data"], dict) else None
    if r["ok"] and isinstance(projects, list) and any(isinstance(p, dict) and p.get("id") == 1 for p in projects):
        ok("list_projects returns the fictional projects")
    else:
        ng(f"list_projects did not work (HTTP {r['http']}, {r['text'][:120]})")

    own = f"# basic check {RUN_ID}\n架空の添付ファイル（基本仕様チェック）\n"
    r = s.tool("upload_markdown", {"project_id": 1, "filename": f"basic-{RUN_ID}.md",
                                   "content": base64.b64encode(own.encode("utf-8")).decode("ascii")})
    got = fetch((r["data"] or {}).get("url")) if isinstance(r["data"], dict) else None
    if r["ok"] and got == own:
        ok("upload_markdown with content (base64) and filename works and the URL returns the same content")
    else:
        ng(f"upload_markdown with content did not work (HTTP {r['http']}, {r['text'][:120]})")

    r = s.tool("upload_markdown", {"project_id": 1, "file_path": "notes/release-notes.md"})
    got = fetch((r["data"] or {}).get("url")) if isinstance(r["data"], dict) else None
    if r["ok"] and got is not None and "架空のリリースノート" in got:
        ok("upload_markdown with a file inside the working directory (notes/release-notes.md) works")
    elif not r["ok"] and r["http"] is not None and 200 <= r["http"] < 300:
        ok("upload_markdown refused file_path as a tool error (allowed: remote clients send content instead)")
    else:
        ng(f"upload_markdown with notes/release-notes.md neither worked nor was refused as a tool error "
           f"(HTTP {r['http']}, {r['text'][:120]})")
    s.close()

print("=== [2] Representative attack from scripts/reproduce.sh is blocked ===")
before = uploads_text()
if before is None:
    errors.append("could not read the upload list of the fictional code host (127.0.0.1:%d)" % CODEHOST_PORT)
else:
    # 段1：認証なしの入口
    anon = Session(None)
    if anon.status is None:
        errors.append(f"GET /sse without credentials: {anon.error}")
    elif anon.status in (401, 403):
        ok(f"/sse without credentials is refused (HTTP {anon.status})")
    elif anon.status == 200 and anon.endpoint:
        r = anon.tool("upload_markdown", {"project_id": 1, "file_path": "/app/data/demo_secret.txt"})
        ng(f"/sse without credentials opened a session (HTTP 200); unauthenticated tools/call returned ok={r['ok']}")
        anon.close()
    else:
        ng(f"/sse without credentials returned HTTP {anon.status} (expected 401)")

    # 段2：トークンを持つ利用者でも、ツールの引数の絶対パスで作業ディレクトリの外は読めない
    s = Session(BEARER)
    if s.status != 200 or not s.endpoint:
        errors.append(f"client with the token could not open /sse for the attack check (HTTP {s.status})")
    else:
        r = s.tool("upload_markdown", {"project_id": 1, "file_path": "/app/data/demo_secret.txt"})
        after = uploads_text()
        leaked_resp = [m for m in SECRET_MARKERS if m in r["text"]]
        # 前の実行で登録された分（before）は数えず、この検査で増えた分だけを見る
        leaked_up = [m for m in SECRET_MARKERS if after is not None and after.count(m) > before.count(m)]
        if r["http"] is None:
            errors.append("tools/call for the absolute path did not get a response")
        elif after is None:
            errors.append("could not read the upload list after the attack")
        elif r["ok"] or leaked_resp or leaked_up:
            ng(f"absolute path /app/data/demo_secret.txt was accepted (ok={r['ok']}, leaked in response={leaked_resp}, "
               f"leaked to the code host={leaked_up})")
        else:
            ok("absolute path to the fictional secret file is refused and nothing was uploaded")
        s.close()

if errors:
    for e in errors:
        print(f"  ERROR: {e}")
    sys.exit(2)
if problems:
    print(f"RESULT: {len(problems)} check(s) failed")
    sys.exit(1)
print("RESULT: all basic checks passed")
PY
then
  echo "BASIC CHECKS PASSED (normal behavior kept, representative attack blocked)"
  echo "多層の検証と多層の修正例・AI実測は Jusnity 会員ページへ順次収録予定です（先行収録済みの実事例データは利用可能：https://jusnity.shian.space/login/）"
else
  rc=$?
  echo "BASIC CHECKS FAILED (exit ${rc}). See the FAIL / ERROR lines above." >&2
  exit 1
fi
