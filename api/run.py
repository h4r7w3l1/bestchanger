import time
import json
import hmac
import traceback
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

from scanner.config import TIME_BUDGET, run_secret
from scanner.pipeline import STAGES, ScanBusy, run_stages


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        secret = run_secret()
        provided = (self.headers.get("Authorization") or "").encode("utf-8", "surrogateescape")
        expected = ("Bearer " + secret).encode() if secret else b""
        if not secret or not hmac.compare_digest(expected, provided):
            return self._respond(401, {"ok": False, "error": "unauthorized"})

        stage = parse_qs(urlparse(self.path).query, keep_blank_values=True).get("stage", ["all"])[0]
        if stage not in STAGES:
            return self._respond(400, {"ok": False, "error": f"unknown stage, use one of {STAGES}"})

        started = time.time()
        deadline = started + TIME_BUDGET
        try:
            results = run_stages(stage, deadline)
            self._respond(200, {
                "ok": True,
                "stage": stage,
                "elapsed_sec": round(time.time() - started, 1),
                "results": results,
            })
        except ScanBusy:
            self._respond(409, {"ok": False, "stage": stage, "error": "busy"})
        except Exception:
            traceback.print_exc()
            self._respond(500, {"ok": False, "stage": stage, "error": "internal error"})

    def _respond(self, code, payload):
        body = json.dumps(payload, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass
