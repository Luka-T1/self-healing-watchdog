"""A deliberately flaky HTTP service used by the demo.

The watchdog exports WATCHDOG_RESTART_COUNT to every child. While that count is below
--fail-starts, this service logs an out-of-memory error and dies; afterwards it serves
/health normally. That makes the first N starts fail and the next one heal.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = b"ok" if self.path == "/health" else b"flaky-service"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--fail-starts", type=int, default=2)
    args = ap.parse_args()

    attempt = int(os.environ.get("WATCHDOG_RESTART_COUNT", "0"))
    print(f"flaky-service: start attempt {attempt + 1}", flush=True)
    if attempt < args.fail_starts:
        time.sleep(0.3)
        print("ERROR worker pool exhausted heap: MemoryError: Cannot allocate memory", flush=True)
        print("FATAL: exiting with status 1", flush=True)
        return 1
    print(f"flaky-service: healthy, listening on :{args.port}", flush=True)
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
