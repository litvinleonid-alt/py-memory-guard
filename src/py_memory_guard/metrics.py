"""Lightweight stdlib Prometheus /metrics and JSON /healthz HTTP endpoint for headless services."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .guard import AlertLevel, MemoryGuard, MemorySnapshot

_LEVEL_CODE = {
    AlertLevel.OK: 0,
    AlertLevel.SOFT: 1,
    AlertLevel.HARD: 2,
    AlertLevel.PANIC: 3,
}


def format_prometheus_metrics(snap: MemorySnapshot) -> str:
    """Format a MemorySnapshot in Prometheus text exposition format (version 0.0.4)."""
    lines = [
        "# HELP py_memory_guard_rss_bytes Current process resident set size in bytes.",
        "# TYPE py_memory_guard_rss_bytes gauge",
        f"py_memory_guard_rss_bytes {snap.rss_bytes}",
        "# HELP py_memory_guard_available_bytes System available RAM in bytes.",
        "# TYPE py_memory_guard_available_bytes gauge",
        f"py_memory_guard_available_bytes {snap.avail_bytes}",
        "# HELP py_memory_guard_system_percent System memory utilization percentage.",
        "# TYPE py_memory_guard_system_percent gauge",
        f"py_memory_guard_system_percent {snap.sys_percent:.2f}",
        "# HELP py_memory_guard_alert_level Current alert tier (0=ok, 1=soft, 2=hard, 3=panic).",
        "# TYPE py_memory_guard_alert_level gauge",
        f"py_memory_guard_alert_level {_LEVEL_CODE.get(snap.level, 0)}",
    ]
    return "\n".join(lines) + "\n"


class MemoryMetricsServer:
    """Zero-dependency background HTTP server serving /metrics (Prometheus) and /healthz (JSON)."""

    def __init__(
        self,
        guard: MemoryGuard | None = None,
        *,
        host: str = "127.0.0.1",
        port: int = 9108,
    ) -> None:
        self.guard = guard or MemoryGuard(allow_hard_exit=False)
        self.host = host
        self._requested_port = int(port)
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        if self._server is not None:
            return int(self._server.server_address[1])
        return self._requested_port

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self) -> "MemoryMetricsServer":
        if self._server is not None:
            return self
        guard = self.guard

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/metrics":
                    snap = guard.sample()
                    body = format_prometheus_metrics(snap).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                if self.path in ("/healthz", "/health", "/"):
                    snap = guard.sample()
                    status_code = 200 if snap.level in (AlertLevel.OK, AlertLevel.SOFT) else 503
                    body = json.dumps(snap.to_dict(), indent=2).encode("utf-8")
                    self.send_response(status_code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                self.send_response(404)
                self.end_headers()

        self._server = ThreadingHTTPServer((self.host, self._requested_port), _Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="py-memory-guard-metrics",
            daemon=True,
        )
        self._thread.start()
        return self

    def stop(self) -> None:
        srv = self._server
        self._server = None
        if srv is not None:
            srv.shutdown()
            srv.server_close()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

    def __enter__(self) -> "MemoryMetricsServer":
        return self.start()

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        self.stop()
        return False
