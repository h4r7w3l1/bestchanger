import time
import asyncio
import logging
import ipaddress
import dns.asyncresolver
from urllib.parse import urlparse

from scanner.config import rescan_hours
from scanner.db import (
    get_active_exchangers, insert_history, insert_history_add, update_history,
    get_existing_dns_and_asn, insert_dns_record, insert_asn_record,
    get_state, set_state, mark_checked,
)
from scanner.tg import notify

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

RECORD_TYPES = ["A", "AAAA", "CNAME", "MX", "NS", "TXT", "SOA", "PTR", "SRV", "CAA", "SPF", "DS", "DNSKEY", "TLSA", "HINFO", "SSHFP"]


def clean_domain(url):
    return urlparse(url).netloc


async def get_asn(ip_addresses, resolver):
    asns = set()
    for ip in ip_addresses:
        try:
            addr = ipaddress.ip_address(ip)
            ptr = addr.reverse_pointer
            if addr.version == 6:
                ptr = ptr.removesuffix(".ip6.arpa")
                zone = "origin6.asn.cymru.com"
            else:
                ptr = ptr.removesuffix(".in-addr.arpa")
                zone = "origin.asn.cymru.com"
            answers = await resolver.resolve(f"{ptr}.{zone}", "TXT")
            txt = b" ".join(answers[0].strings).decode()
            parts = [p.strip() for p in txt.split("|")]
            cc = parts[2] if len(parts) > 2 else ""
            for asn in parts[0].split() if parts else []:
                if asn.isdigit():
                    asns.add(f"AS{asn}" + (f" ({cc})" if cc else ""))
        except Exception as e:
            logging.warning(f"ASN не найден для IP {ip}: {e}")
    return asns if asns else {"Unknown"}


async def get_dns_records(domain, resolver, deadline):
    """Return (records, finished). NXDOMAIN finishes the name. Other errors do not."""
    records = []
    failed = False
    for record_type in RECORD_TYPES:
        if time.time() > deadline:
            return records, False
        try:
            answers = await resolver.resolve(domain, record_type)
            if answers:
                for answer in answers:
                    records.append((record_type, str(answer)))
        except dns.resolver.NoAnswer:
            pass
        except dns.resolver.NXDOMAIN:
            return records, True
        except Exception as e:
            logging.warning(f"Не удалось получить {record_type} для {domain}: {e}")
            failed = True
    return records, not failed


async def process_dns_and_asn(exchanger_id, url, scan_id, resolver, deadline):
    """Return (finished, inserted). Unfinished means the budget ran out or a query failed."""
    if time.time() > deadline:
        return False, 0
    domain = clean_domain(url)
    if not domain:
        return True, 0

    existing_records = await asyncio.to_thread(get_existing_dns_and_asn, exchanger_id)
    existing_dns_records = {(rec[0], rec[1]) for rec in existing_records}
    existing_asns = {rec[1] for rec in existing_records if rec[0] == "ASN"}

    dns_records, finished = await get_dns_records(domain, resolver, deadline)
    inserted = 0

    for record_type, record_value in dns_records:
        if (record_type, record_value) not in existing_dns_records:
            await asyncio.to_thread(insert_dns_record, exchanger_id, record_type, record_value)
            await asyncio.to_thread(insert_history_add, scan_id, exchanger_id, record_type, "Not Found", record_value)
            inserted += 1

    if not finished or time.time() > deadline:
        return False, inserted

    ip_addresses = {value for record_type, value in dns_records if record_type in ("A", "AAAA")}

    if ip_addresses:
        asns = await get_asn(ip_addresses, resolver)
        for asn in asns:
            if asn not in existing_asns:
                await asyncio.to_thread(insert_asn_record, exchanger_id, asn)
                await asyncio.to_thread(insert_history_add, scan_id, exchanger_id, "ASN", ", ".join(existing_asns) if existing_asns else "Not Found", asn)
                inserted += 1
    await asyncio.to_thread(mark_checked, exchanger_id, "dns")
    return True, inserted


async def _run(scan_id, deadline, chunk_size=50):
    resolver = dns.asyncresolver.Resolver()
    resolver.timeout = 2
    resolver.lifetime = 4
    last_id = await asyncio.to_thread(get_state, "dns")
    processed = 0
    changed_rows = 0
    resumed = last_id > 0
    completed = False

    while time.time() < deadline:
        batch = await asyncio.to_thread(
            get_active_exchangers,
            after_id=last_id,
            limit=chunk_size,
            stage="dns",
            max_age_hours=rescan_hours(),
        )
        if not batch:
            completed = True
            last_id = 0
            await asyncio.to_thread(set_state, "dns", 0)
            break
        tasks = [process_dns_and_asn(id, url, scan_id, resolver, deadline) for id, url in batch]
        results = await asyncio.gather(*tasks)
        changed_rows += sum(inserted for _, inserted in results)
        confirmed = 0
        for ok, _inserted in results:
            if not ok:
                break
            confirmed += 1
        if confirmed == 0:
            break
        processed += confirmed
        last_id = batch[confirmed - 1][0]
        await asyncio.to_thread(set_state, "dns", last_id)

    if not completed:
        await asyncio.to_thread(set_state, "dns", last_id)
    return {
        "processed": processed,
        "changed_rows": changed_rows,
        "completed": completed,
        "next_last_id": 0 if completed else last_id,
        "resumed": resumed,
    }


async def _run_wrapper(deadline):
    scan_id = await asyncio.to_thread(insert_history, "Sequential DNS records and ASN detect")
    result = {}
    try:
        result = await _run(scan_id, deadline)
    finally:
        await asyncio.to_thread(update_history, scan_id, result.get("changed_rows", 0))
    result["scan_id"] = scan_id
    return result


def run_sync(deadline):
    start_time = time.time()
    result = asyncio.run(_run_wrapper(deadline))
    elapsed = int(time.time() - start_time)
    result["elapsed_sec"] = elapsed
    notify(
        f"✅ DNS-записи и ASN: обработано {result['processed']}, изменено {result['changed_rows']}\n"
        f"🔁 Завершено полностью: {result['completed']}\n"
        f"⏳ Время выполнения: {elapsed} сек."
    )
    return result
