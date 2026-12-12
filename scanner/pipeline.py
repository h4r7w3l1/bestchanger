import logging
import secrets
import time

from scanner.config import bestchange_api_key, database_url

STAGES = ("scan", "waf", "dns", "all")


class ScanBusy(RuntimeError):
    pass


def run_stages(stage, deadline):
    database_url()
    from scanner.db import acquire_run, release_run

    token = secrets.token_hex(16)
    if not acquire_run(token):
        raise ScanBusy("scan already running")
    results = {}
    try:
        if stage in ("scan", "all"):
            bestchange_api_key()
            from scanner import scan
            results["scan"] = scan.run(deadline)
        if stage in ("waf", "all") and time.time() < deadline:
            from scanner import waf_cms
            results["waf"] = waf_cms.run_sync(deadline)
        if stage in ("dns", "all") and time.time() < deadline:
            from scanner import dns_asn
            results["dns"] = dns_asn.run_sync(deadline)
        return results
    finally:
        try:
            release_run(token)
        except Exception:
            logging.exception("run lease release failed")
