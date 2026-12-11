import os
import sys
import time
import asyncio
import logging
import ipaddress
import dns.asyncresolver
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scanner.db import (
    get_exchangers, insert_history, insert_history_add, update_history,
    get_existing_dns_and_asn, insert_dns_record, insert_asn_record,
    get_state, set_state,
)
from scanner.tg import notify

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

RECORD_TYPES = ["A", "AAAA", "CNAME", "MX", "NS", "TXT", "SOA", "PTR", "SRV", "CAA", "DS", "DNSKEY", "TLSA", "HINFO", "SSHFP"]


def clean_domain(url):
    return urlparse(url).netloc


async def get_asn(ip_addresses, resolver):
    asns = set()
    for ip in ip_addresses:
        try:
            ptr = ipaddress.ip_address(ip).reverse_pointer
            answers = await resolver.resolve(f"{ptr}.origin.asn.cymru.com", "TXT")
            txt = b" ".join(answers[0].strings).decode()
            parts = [p.strip() for p in txt.split("|")]
            if parts and parts[0].isdigit():
                cc = parts[2] if len(parts) > 2 else ""
                asns.add(f"AS{parts[0]}" + (f" ({cc})" if cc else ""))
        except Exception as e:
            logging.warning(f"ASN не найден для IP {ip}: {e}")
    return asns if asns else {"Unknown"}


async def get_dns_records(domain, resolver):
    records = []
    for record_type in RECORD_TYPES:
        try:
            answers = await resolver.resolve(domain, record_type)
            if answers:
                for answer in answers:
                    records.append((record_type, str(answer)))
        except dns.resolver.NoAnswer:
            pass
        except Exception as e:
            logging.warning(f"Не удалось получить {record_type} для {domain}: {e}")
    return records


async def process_dns_and_asn(exchanger_id, url, scan_id, resolver, deadline):
    if time.time() > deadline:
        return
    domain = clean_domain(url)

    existing_records = get_existing_dns_and_asn(exchanger_id)
    existing_dns_records = {(rec[0], rec[1]) for rec in existing_records}
    existing_asns = {rec[1] for rec in existing_records if rec[0] == "ASN"}

    dns_records = await get_dns_records(domain, resolver)

    for record_type, record_value in dns_records:
        if (record_type, record_value) not in existing_dns_records:
            insert_dns_record(exchanger_id, record_type, record_value)
            insert_history_add(scan_id, exchanger_id, record_type, "Not Found", record_value)

    ip_addresses = {value for record_type, value in dns_records if record_type in ("A", "AAAA")}

    if ip_addresses:
        asns = await get_asn(ip_addresses, resolver)
        for asn in asns:
            if asn not in existing_asns:
                insert_asn_record(exchanger_id, asn)
                insert_history_add(scan_id, exchanger_id, "ASN", ", ".join(existing_asns) if existing_asns else "Not Found", asn)


async def _run(scan_id, deadline, chunk_size=50):
    resolver = dns.asyncresolver.Resolver()
    last_id = get_state("dns")
    processed = 0
    resumed = last_id > 0

    while time.time() < deadline:
        batch = get_exchangers(after_id=last_id, limit=chunk_size)
        if not batch:
            last_id = 0
            set_state("dns", 0)
            break
        tasks = [process_dns_and_asn(id, url, scan_id, resolver, deadline) for id, url in batch]
        await asyncio.gather(*tasks)
        processed += len(batch)
        last_id = batch[-1][0]
        set_state("dns", last_id)

    completed = last_id == 0
    if not completed:
        set_state("dns", last_id)
    return {
        "processed": processed,
        "completed": completed,
        "next_last_id": 0 if completed else last_id,
        "resumed": resumed,
    }


async def _run_wrapper(deadline):
    scan_id = insert_history("Sequential DNS records and ASN detect")
    result = {}
    try:
        result = await _run(scan_id, deadline)
    finally:
        update_history(scan_id, result.get("processed", 0))
    result["scan_id"] = scan_id
    return result


def run_sync(deadline):
    start_time = time.time()
    result = asyncio.run(_run_wrapper(deadline))
    elapsed = int(time.time() - start_time)
    result["elapsed_sec"] = elapsed
    notify(
        f"✅ DNS-записи и ASN: обработано {result['processed']}\n"
        f"🔁 Завершено полностью: {result['completed']}\n"
        f"⏳ Время выполнения: {elapsed} сек."
    )
    return result
