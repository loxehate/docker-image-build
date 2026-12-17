"""告警接收 HTTP server（Python 标准库 http.server，零依赖）。

用法：
    python -m alert_ingest.server --port 5000 --store ./events.jsonl \
        --token <webhook-token> --domain https://monitor.example.com

路由：
    POST /webhook/n9e          夜莺 webhook（jsonMarshal $events）
    POST /api/v1/alert/callback 同上别名
    GET  /healthz               健康检查

鉴权：配置 --token 后，请求须带 X-Ops-Webhook-Token 头（或 ?token=）。
未配置 token 时仅允许本机（127.0.0.1）访问，防止公网裸露。
仅监听、解析、落库；不触发诊断、不写夜莺。诊断由后续 RCA Core 接管。
"""
import argparse
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .handler import WebhookHandler
from .store import JsonlEventStore

MAX_BODY = 8 * 1024 * 1024  # 8MB，防超大 payload


def build_handler(store: JsonlEventStore, token: str = "", domain: str = "",
                  dedup_window: int = 300):
    webhook = WebhookHandler(store, dedup_window=dedup_window, domain=domain)

    class AlertHandler(BaseHTTPRequestHandler):
        server_version = "AlertIngest/1.0"

        def _auth_ok(self):
            client_ip = self.client_address[0]
            if not token:
                return client_ip in ("127.0.0.1", "::1")
            supplied = self.headers.get("X-Ops-Webhook-Token", "")
            if not supplied and "?" in self.path:
                from urllib.parse import urlparse, parse_qs
                supplied = parse_qs(urlparse(self.path).query).get("token", [""])[0]
            return hmac.compare_digest(supplied, token)

        def _send(self, code: int, obj: dict):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.split("?")[0] in ("/healthz", "/health"):
                self._send(200, {"ok": True, "service": "alert-ingest"})
            else:
                self._send(404, {"ok": False, "error": "not found"})

        def do_POST(self):
            path = self.path.split("?")[0]
            if path not in ("/webhook/n9e", "/api/v1/alert/callback"):
                self._send(404, {"ok": False, "error": "not found"})
                return
            if not self._auth_ok():
                self._send(401, {"ok": False, "error": "unauthorized"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0 or length > MAX_BODY:
                self._send(413 if length > MAX_BODY else 400,
                           {"ok": False, "error": "invalid body length"})
                return
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as e:
                self._send(400, {"ok": False, "error": f"invalid json: {e}"})
                return
            try:
                result = webhook.handle_payload(payload)
            except Exception as e:  # 接收端不因单条坏事件整体崩溃
                self._send(500, {"ok": False, "error": str(e)})
                return
            self._send(200 if result.get("ok") else 400, result)

        def log_message(self, fmt, *args):
            # 精简日志；避免打印 body（含告警内容）
            pass

    return AlertHandler


def main(argv=None):
    ap = argparse.ArgumentParser(description="Nightingale alert webhook ingest")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--store", default="./events.jsonl")
    ap.add_argument("--token", default=os.environ.get("OPS_WEBHOOK_TOKEN", ""))
    ap.add_argument("--domain", default=os.environ.get("N9E_DOMAIN", ""))
    ap.add_argument("--dedup-window", type=int, default=300)
    args = ap.parse_args(argv)

    store = JsonlEventStore(args.store)
    handler_cls = build_handler(store, token=args.token, domain=args.domain,
                                dedup_window=args.dedup_window)
    srv = ThreadingHTTPServer((args.host, args.port), handler_cls)
    print(f"alert-ingest listening on {args.host}:{args.port} -> {args.store}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
