"""Fixed-label metrics and redacted events. Telemetry never carries request bodies."""

import json
import os
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Full, Queue

import httpx

counts = Counter(
    dict.fromkeys(
        (
            "limit",
            "guard",
            "reserved",
            "fallback",
            "tokens",
            "http",
            "error",
            "dropped",
        ),
        0,
    )
)
lock = threading.Lock()
pending = Queue(512)


def export():
    with httpx.Client(timeout=2, trust_env=False) as client:
        while True:
            item = pending.get()
            try:
                client.post(
                    "http://loki:3100/loki/api/v1/push", json=item
                ).raise_for_status()
            except httpx.HTTPError:
                with lock:
                    counts["dropped"] += 1


enabled = os.getenv("OBSERVE") == "1"
if enabled:
    threading.Thread(target=export, daemon=True).start()


def event(name, value=1, *, service="app", **fields):
    with lock:
        counts[name] += value
    if not enabled:
        return
    line = json.dumps(dict(event=name, value=value, **fields), default=str)
    print(line, flush=True)
    try:
        pending.put_nowait(
            {
                "streams": [
                    {
                        "stream": {"service": service, "event": name},
                        "values": [[str(time.time_ns()), line]],
                    }
                ]
            }
        )
    except Full:
        with lock:
            counts["dropped"] += 1


class Metrics(BaseHTTPRequestHandler):
    def do_GET(self):
        with lock:
            data = "".join(
                f"bpta_{key}_total {n}\n" for key, n in counts.items()
            ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def serve():
    if enabled:
        server = ThreadingHTTPServer(("0.0.0.0", 9100), Metrics)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server
