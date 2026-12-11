import os
import sys
import time
import re
import json
import asyncio
import logging
import httpx
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scanner.wafsig import waf_sig
from scanner.db import (
    get_exchangers, update_platform_and_waf, insert_history, insert_history_add,
    get_existing_platform_and_waf, update_exchanger_headers, update_history,
    get_state, set_state,
)
from scanner.tg import notify

CF_PROXY = os.getenv("CF_PROXY")

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

platform_patterns = {
    "premiumexchanger": re.compile(r"\b(premiumexchanger|premium_session_id|exchanger_premium)\b", re.IGNORECASE),
    "exchanger-cms": re.compile(r"\bexchanger-cms|/public-api-get-software|exchanger_cms\b", re.IGNORECASE),
}

api_patterns = {
    "exchanger-cms": ["/public-api-get-software"],
    "boxexchanger": ["/service/api-docs/_nuxt/_CONFIG.js"],
    "iexexchanger": [r"/dist/main\.[a-f0-9]+\.js"],
    "premiumexchanger": ["/premium_script.js"],
}

waf_patterns = {name: re.compile(sig, re.IGNORECASE) for name, sig in waf_sig.items()}


def clean_url(url):
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


async def is_cloudflare(headers, content):
    cf_patterns = [
        r"Ray ID: [0-9a-fA-F]{16}",
        r"cf-chl-bypass",
        r"cf_captcha_kind",
        r"<title>.*?(Just a moment|Un momento|Ein Moment|Un instant|Подождите).*?</title>",
        r"(checking your browser|проверка браузера|verificando su navegador|vérification de votre navigateur)",
        r"(DDoS protection by Cloudflare|Cloudflare Ray ID|Cloudflare vérification|Защита Cloudflare)",
    ]
    return any(re.search(pattern, content, re.IGNORECASE) for pattern in cf_patterns)


async def check_platform(headers, content):
    for platform_name, pattern in platform_patterns.items():
        if pattern.search(headers) or pattern.search(content):
            return platform_name, "header/content match"
    return "Unknown", "no match"


async def check_api_for_platform(client, url):
    for platform, endpoints in api_patterns.items():
        for endpoint in endpoints:
            try:
                api_url = f"{url.rstrip('/')}{endpoint}"
                response = await client.get(api_url)
                if response.status_code != 200:
                    continue

                content = response.text
                if platform == "boxexchanger":
                    match = re.search(r'BASE_URL:"(https?://[^"]+)"', content)
                    if match and clean_url(match.group(1)) == clean_url(url):
                        return "boxexchanger", f"API match ({endpoint})"

                elif platform == "exchanger-cms":
                    try:
                        data = json.loads(content)
                        if isinstance(data.get("result"), list) and len(data["result"]) >= 2:
                            return "exchanger-cms", f"API match ({endpoint})"
                    except json.JSONDecodeError:
                        continue

                elif platform == "premiumexchanger":
                    if "premium_script.js" in content:
                        return "premiumexchanger", f"API match ({endpoint})"

                elif platform == "iexexchanger":
                    match = re.search(api_patterns["iexexchanger"][0], content)
                    if match:
                        js_url = f"{url.rstrip('/')}{match.group()}"
                        js_response = await client.get(js_url)
                        if js_response.status_code == 200:
                            js_content = js_response.text
                            if "iEXExchanger initiated" in js_content or "License agreement for the iEXExchanger" in js_content:
                                return "iexexchanger", f"API match ({endpoint})"

            except httpx.RequestError as e:
                logging.warning(f"Ошибка при запросе к API {url}: {e}")
    return "Unknown", "no match"


async def fetch_url(client, sem, id, url, scan_id, deadline, retries=2):
    if time.time() > deadline:
        return 0
    url = clean_url(url)
    domain = urlparse(url).netloc

    async with sem:
        for attempt in range(retries):
            if time.time() > deadline:
                return 0
            try:
                response = await client.get(url)
                content = response.text

                if await is_cloudflare(response.headers, content):
                    logging.info(f"🔒 Cloudflare-заглушка на {url}")
                    if CF_PROXY:
                        proxy_url = f"{CF_PROXY}/{domain}"
                        response = await client.get(proxy_url)
                        content = response.text

                waf = "Not used"
                for waf_name, pattern in waf_patterns.items():
                    if pattern.search(str(response.headers)):
                        waf = waf_name
                        break

                platform, platform_method = await check_platform(str(response.headers), content)
                if platform == "Unknown":
                    platform, platform_method = await check_api_for_platform(client, url)

                logging.info(f"✅ {url} → WAF: {waf}, Platform: {platform} (via {platform_method})")

                existing_platform, existing_waf = get_existing_platform_and_waf(id)
                changed_rows = 0

                if existing_platform != platform or existing_waf != waf:
                    if existing_platform != platform:
                        insert_history_add(scan_id, id, "platform", existing_platform, platform)
                        changed_rows += 1
                    if existing_waf != waf:
                        insert_history_add(scan_id, id, "waf_status", existing_waf, waf)
                        changed_rows += 1
                    update_platform_and_waf(id, platform, waf)

                headers_data = {
                    "headers": dict(response.headers),
                    "cookies": {key: value for key, value in response.cookies.items()},
                }
                update_exchanger_headers(id, headers_data)

                return changed_rows

            except httpx.TimeoutException as e:
                logging.warning(f"⚠️ Таймаут {url}: {e} (попытка {attempt + 1}/{retries})")
            except httpx.RequestError as e:
                logging.warning(f"⚠️ Ошибка {url}: {e} (попытка {attempt + 1}/{retries})")

    return 0


async def _run(scan_id, deadline, chunk_size=50, concurrency=30):
    sem = asyncio.Semaphore(concurrency)
    last_id = get_state("waf")
    total_changed_rows = 0
    processed = 0
    resumed = last_id > 0

    timeout = httpx.Timeout(10.0, connect=20.0)
    async with httpx.AsyncClient(http2=True, timeout=timeout) as client:
        while time.time() < deadline:
            batch = get_exchangers(after_id=last_id, limit=chunk_size)
            if not batch:
                last_id = 0
                set_state("waf", 0)
                break
            tasks = [fetch_url(client, sem, id, url, scan_id, deadline) for id, url in batch]
            results = await asyncio.gather(*tasks)
            total_changed_rows += sum(results)
            processed += len(batch)
            last_id = batch[-1][0]
            set_state("waf", last_id)

    completed = last_id == 0
    if not completed:
        set_state("waf", last_id)
    return {
        "processed": processed,
        "changed_rows": total_changed_rows,
        "completed": completed,
        "next_last_id": 0 if completed else last_id,
        "resumed": resumed,
    }


async def _run_wrapper(deadline):
    scan_id = insert_history("Sequential WAF and CMS detect")
    result = {"changed_rows": 0}
    try:
        result = await _run(scan_id, deadline)
    finally:
        update_history(scan_id, result.get("changed_rows", 0))
    result["scan_id"] = scan_id
    return result


def run_sync(deadline):
    start_time = time.time()
    result = asyncio.run(_run_wrapper(deadline))
    elapsed = int(time.time() - start_time)
    result["elapsed_sec"] = elapsed
    notify(
        f"✅ WAF и платформы: обработано {result['processed']}, изменено {result['changed_rows']}\n"
        f"🔁 Завершено полностью: {result['completed']}\n"
        f"⏳ Время выполнения: {elapsed} сек."
    )
    return result
