import os
import sys
import time
import json
import traceback
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RUN_SECRET = os.getenv("RUN_SECRET")
TIME_BUDGET = int(os.getenv("TIME_BUDGET", "270"))
STAGES = ("scan", "waf", "dns", "all")


def run_stages(stage, deadline):
    results = {}
    if stage in ("scan", "all"):
        from scanner import scan
        results["scan"] = scan.run(deadline)
    if stage in ("waf", "all") and time.time() < deadline:
        from scanner import waf_cms
        results["waf"] = waf_cms.run_sync(deadline)
    if stage in ("dns", "all") and time.time() < deadline:
        from scanner import dns_asn
        results["dns"] = dns_asn.run_sync(deadline)
    return results


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if RUN_SECRET and self.headers.get("Authorization") != "Bearer " + RUN_SECRET:
            return self._respond(401, {"ok": False, "error": "unauthorized"})

        stage = parse_qs(urlparse(self.path).query).get("stage", ["all"])[0]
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
        except Exception as e:
            self._respond(500, {
                "ok": False,
                "stage": stage,
                "error": str(e),
                "trace": traceback.format_exc(),
            })

    def _respond(self, code, payload):
        body = json.dumps(payload, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass
