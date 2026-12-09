#!/usr/bin/env python3
"""9router bridge for Antigravity CLI custom models.

Antigravity CLI speaks the Gemini API. 9router's OpenAI-compatible endpoint is
the one that reliably forwards function declarations and tool calls. This
server translates between the two, so agy custom models can use 9router combo
models with working tool calls.

Run:
    NINEROUTER_API_KEY=... python3 bridge/9router_gemini_bridge.py

Point agy at it with:
    GOOGLE_GEMINI_BASE_URL=http://127.0.0.1:20129
    GEMINI_API_KEY=<same value as NINEROUTER_API_KEY>

Endpoints:
    GET  /__health
    GET  /v1beta/models
    POST /v1beta/models/<model>:generateContent
    POST /v1beta/models/<model>:streamGenerateContent?alt=sse
"""

from __future__ import annotations

import http.client
import http.server
import json
import os
import re
import sys
import urllib.parse
from typing import Any

# Allow running as `python3 bridge/9router_gemini_bridge.py`.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ConfigError, describe, load_config, resolve_model  # noqa: E402
from convert import (  # noqa: E402
    extract_schemas,
    gemini_error,
    gemini_to_openai,
    model_list,
    normalize_gemini_tool_calls,
    openai_to_gemini,
)

BASE_URL = os.environ.get("NINEROUTER_BASE_URL", "http://127.0.0.1:20128").rstrip("/")
if BASE_URL.endswith("/v1"):
    OPENAI_URL = BASE_URL + "/chat/completions"
else:
    OPENAI_URL = BASE_URL + "/v1/chat/completions"
OPENAI_URL = os.environ.get("NINEROUTER_OPENAI_URL", OPENAI_URL)
API_KEY = os.environ.get("NINEROUTER_API_KEY", "").strip()
LISTEN_HOST = os.environ.get("BRIDGE_HOST", "127.0.0.1")
LISTEN_PORT = int(os.environ.get("BRIDGE_PORT", "20129"))
QUIET = os.environ.get("AGY9_LOG_LEVEL", "").lower() == "quiet"
DEBUG = os.environ.get("AGY9_DEBUG", "").lower() in {"1", "true", "yes"}
DEBUG_DIR = os.environ.get("AGY9_DEBUG_DIR", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CONFIG_PATH = os.environ.get(
    "AGY9_CONFIG", os.path.expanduser("~/.config/agy9/config.json")
)
CONFIG: dict[str, Any] = {}

MODEL_PATH = re.compile(r"^/(?:v1beta/)?models/(?P<model>[^/:]+):(?P<method>[A-Za-z]+)$")
UPSTREAM = urllib.parse.urlparse(OPENAI_URL)
UPSTREAM_CLASS = (
    http.client.HTTPSConnection if UPSTREAM.scheme == "https" else http.client.HTTPConnection
)


def log(message: str) -> None:
    if not QUIET:
        print(message, file=sys.stderr, flush=True)


def bearer(value: str) -> str:
    value = value.strip()
    return value if value.lower().startswith("bearer ") else f"Bearer {value}"


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: N802
        return

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _sse(self, payload: dict[str, Any]) -> None:
        body = ("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def _upstream(self, request: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": bearer(API_KEY),
        }
        body = json.dumps(request, ensure_ascii=False).encode("utf-8")
        connection = UPSTREAM_CLASS(UPSTREAM.hostname, UPSTREAM.port or 80, timeout=600)
        try:
            connection.request("POST", UPSTREAM.path or "/v1/chat/completions", body=body, headers=headers)
            response = connection.getresponse()
            raw = response.read()
            try:
                parsed = json.loads(raw.decode("utf-8", "replace"))
            except Exception:
                parsed = {"error": {"message": raw.decode("utf-8", "replace")[:1000]}}
            return response.status, parsed
        finally:
            connection.close()

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/__health":
            self._json(200, {"ok": True, "upstream": OPENAI_URL, **describe(CONFIG)})
            return
        if self.path.rstrip("/") in {"/v1beta/models", "/models"}:
            public_models = list((CONFIG.get("aliases") or {}).keys())
            self._json(200, model_list(public_models))
            return
        self._json(404, gemini_error("not found", 404))

    def do_POST(self) -> None:  # noqa: N802
        match = MODEL_PATH.match(self.path.split("?")[0])
        if not match:
            self._json(404, gemini_error(f"unknown path: {self.path}", 404))
            return
        model_name = match.group("model")
        method = match.group("method")
        if method not in {"generateContent", "streamGenerateContent"}:
            self._json(400, gemini_error(f"unsupported method: {method}", 400))
            return

        length = int(self.headers.get("Content-Length", "0") or "0")
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except Exception as exc:
            self._json(400, gemini_error(f"invalid JSON: {exc}", 400))
            return

        if DEBUG:
            try:
                os.makedirs(DEBUG_DIR, exist_ok=True)
                with open(os.path.join(DEBUG_DIR, "last-gemini-request.json"), "w") as fh:
                    json.dump(body, fh, ensure_ascii=False, indent=2)
                log("debug request keys=" + ",".join(sorted(body.keys())))
                log("debug tools=" + json.dumps(body.get("tools"))[:800])
            except Exception as exc:
                log(f"debug dump failed: {exc}")

        upstream_model = resolve_model(model_name, CONFIG)
        if upstream_model == model_name and model_name.lower().startswith("gemini-"):
            message = (
                f"'{model_name}' is a native Antigravity model, not a 9router model. "
                "In agy9 mode use agy9-fast or agy9-strong. "
                f"To map this ID explicitly, add it to tier_map in {CONFIG_PATH}."
            )
            log(f"rejected native model: {model_name}")
            self._json(400, gemini_error(message, 400))
            return
        schemas = extract_schemas(body)
        request = gemini_to_openai(body, upstream_model)
        try:
            status, response = self._upstream(request)
        except Exception as exc:  # noqa: BLE001
            log(f"upstream error: {exc}")
            self._json(502, gemini_error(f"9router request failed: {exc}", 502))
            return

        if status >= 400:
            message = ""
            if isinstance(response, dict):
                error = response.get("error")
                if isinstance(error, dict):
                    message = str(error.get("message") or "")
                else:
                    message = str(error or "")
            if not message:
                message = json.dumps(response, ensure_ascii=False)[:1000]
            log(f"{model_name} -> {upstream_model} HTTP {status}: {message[:200]}")
            self._json(status, gemini_error(message, status))
            return

        gemini = openai_to_gemini(response, upstream_model)
        normalize_gemini_tool_calls(gemini, schemas)
        parts = gemini["candidates"][0]["content"]["parts"]
        tool_names = [p["functionCall"]["name"] for p in parts if "functionCall" in p]
        log(
            f"{model_name} -> {upstream_model} OK parts={len(parts)} "
            f"tools={len(tool_names)} names={','.join(tool_names) or '-'}"
        )
        if method == "streamGenerateContent":
            self._sse(gemini)
        else:
            self._json(200, gemini)


def main() -> None:
    global CONFIG
    if not API_KEY:
        print("error: NINEROUTER_API_KEY is required", file=sys.stderr)
        raise SystemExit(2)
    try:
        CONFIG = load_config(CONFIG_PATH)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(2)
    except Exception as exc:  # noqa: BLE001
        print(f"error: cannot read {CONFIG_PATH}: {exc}", file=sys.stderr)
        raise SystemExit(2)
    server = http.server.ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), Handler)
    server.daemon_threads = True
    log(
        f"agy9 bridge http://{LISTEN_HOST}:{LISTEN_PORT} -> {OPENAI_URL} "
        f"(fast={CONFIG['models']['fast']}, strong={CONFIG['models']['strong']})"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()