import time
import logging
import concurrent.futures
import requests
from urllib.parse import urljoin

from scanner.config import changers_url, proxy
from scanner.db import (
    insert_history, update_history, get_existing_exchanger, update_exchanger,
    insert_exchanger, get_existing_rating, update_rating, insert_rating,
    insert_history_add, get_state, set_state,
)
from scanner.tg import notify

EXCLUDED_IDS = {496, 500, 508, 492, 497, 498, 499, 501, 503, 504, 512, 515, 510}


def fetch_data():
    try:
        response = requests.get(changers_url(), timeout=20)
        response.raise_for_status()
    except requests.RequestException as exc:
        status = exc.response.status_code if exc.response is not None else ""
        raise RuntimeError(f"BestChange changers request failed: {type(exc).__name__} {status}") from None
    exchangers = response.json()["changers"]
    return [ex for ex in exchangers if isinstance(ex, dict) and "id" in ex and ex["id"] not in EXCLUDED_IDS]


def to_int(value, default=0):
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def get_real_url(url, deadline):
    if not url:
        return url
    if time.time() > deadline:
        return None
    try:
        session = requests.Session()
        outbound = proxy()
        if outbound:
            session.proxies = {"http": outbound, "https": outbound}
        response = session.head(url, allow_redirects=False, timeout=5)
        # Some redirects answer only to GET (405/200 without Location).
        if not response.headers.get("Location") and response.status_code in (200, 405):
            if time.time() > deadline:
                return None
            response = session.get(url, allow_redirects=False, timeout=5)
        location = response.headers.get("Location")
        return urljoin(url, location) if location else url
    except requests.RequestException:
        return url


def map_to_db_format(exchanger, deadline):
    try:
        urls = exchanger.get("urls") or {}
        pages = exchanger.get("pages") or {}
        if not isinstance(urls, dict):
            urls = {}
        if not isinstance(pages, dict):
            pages = {}
        real_url = get_real_url(urls.get("ru") or urls.get("en") or "", deadline)
        if real_url is None:
            return None
        reviews = exchanger.get("reviews") or {}
        if not isinstance(reviews, dict):
            reviews = {}
        return (
            exchanger["id"],
            exchanger.get("name") or "",
            real_url,
            to_int(exchanger.get("reserve")),
            1 if exchanger.get("active") else 0,
            pages.get("ru") or pages.get("en") or "",
            to_int(exchanger.get("rating")),
            to_int(reviews.get("claim")),
            to_int(reviews.get("closed")),
            to_int(reviews.get("neutral")),
            to_int(reviews.get("positive")),
        )
    except Exception as e:
        logging.warning(f"Пропуск обменника {exchanger.get('id')}: {type(e).__name__}: {e}")
        return False


def update_db_batch(records, scan_id):
    changed_rows = 0
    history_records = []

    for new_record in records:
        existing_record = get_existing_exchanger(new_record[0])
        existing_rating = get_existing_rating(new_record[0])
        changed = False

        if existing_record:
            fields = ["name", "url", "reserve", "active", "bestchange_url"]
            changes = [
                (i + 1, old, new)
                for i, (old, new) in enumerate(zip(existing_record[0:5], new_record[1:6]))
                if old != new
            ]
            if changes:
                update_exchanger(*new_record[:6])
                changed = True
                for index, old, new in changes:
                    history_records.append((scan_id, new_record[0], fields[index - 1], old, new))
        else:
            insert_exchanger(*new_record[:6])
            changed = True

        if existing_rating:
            rating_fields = ["bc_rating", "reviews_claim", "reviews_closed", "reviews_neutral", "reviews_positive"]
            rating_changes = [
                (i, old, new)
                for i, (old, new) in enumerate(zip(existing_rating, new_record[6:]))
                if old != new
            ]
            if rating_changes:
                update_rating(new_record[0], *new_record[6:])
                changed = True
                for index, old, new in rating_changes:
                    history_records.append((scan_id, new_record[0], rating_fields[index], old, new))
        else:
            insert_rating(new_record[0], *new_record[6:])

        if changed:
            changed_rows += 1

    for record in history_records:
        insert_history_add(*record)

    return changed_rows


def run(deadline, chunk_size=50):
    start_time = time.time()

    exchangers_data = fetch_data()
    scan_id = insert_history("Add OR Change main Exchange Data")

    last_id = get_state("scan")
    resumed = last_id > 0
    pending = []
    for ex in exchangers_data:
        try:
            ex_id = int(ex["id"])
        except (KeyError, TypeError, ValueError):
            logging.warning(f"Пропуск обменника без id: {ex!r}"[:300])
            continue
        if ex_id > last_id:
            pending.append(ex)
    pending.sort(key=lambda ex: int(ex["id"]))
    processed = 0
    total_changed_rows = 0

    while pending and time.time() < deadline:
        batch, pending = pending[:chunk_size], pending[chunk_size:]
        records = []
        deferred = False
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=15)
        try:
            futures = [executor.submit(map_to_db_format, ex, deadline) for ex in batch]
            for f in concurrent.futures.as_completed(futures):
                if time.time() > deadline:
                    for other in futures:
                        other.cancel()
                    deferred = True
                    break
                record = f.result()
                if record is None:
                    deferred = True
                    break
                if record is False:
                    continue
                records.append(record)
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
        if deferred:
            pending = batch + pending
            break
        total_changed_rows += update_db_batch(records, scan_id)
        processed += len(records)
        last_id = batch[-1]["id"]
        set_state("scan", last_id)

    completed = not pending
    if completed:
        last_id = 0
        set_state("scan", 0)

    update_history(scan_id, total_changed_rows)

    elapsed = int(time.time() - start_time)
    notify(
        f"✅ Обменники обновлены {'полностью' if completed else 'частично'}.\n"
        f"📊 Обработано: {processed}, изменено записей: {total_changed_rows}\n"
        f"🔁 Завершено полностью: {completed}\n"
        f"⏳ Время выполнения: {elapsed} сек."
    )
    return {
        "scan_id": scan_id,
        "exchangers": len(exchangers_data),
        "processed": processed,
        "changed_rows": total_changed_rows,
        "completed": completed,
        "next_last_id": 0 if completed else last_id,
        "resumed": resumed,
        "elapsed_sec": elapsed,
    }
