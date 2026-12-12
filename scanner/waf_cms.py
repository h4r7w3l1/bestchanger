import time
import re
import json
import asyncio
import logging
import httpx
from urllib.parse import urlparse

from scanner.config import cf_proxy, rescan_hours
from scanner.wafsig import waf_sig
from scanner.db import (
    get_active_exchangers, update_platform_and_waf, insert_history, insert_history_add,
    get_existing_platform_and_waf, update_exchanger_headers, update_history,
    get_state, set_state,
)
from scanner.tg import notify

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

# One hit is enough. Tokens are product names and file paths, not the word "exchange".
strong_patterns = {
    "premiumexchanger": re.compile(
        r"premiumexchanger|premium_session_id|exchanger_premium|premium_script\.js|wp-content/plugins/premiumbox",
        re.IGNORECASE,
    ),
    "exchanger-cms": re.compile(r"exchanger-cms|/public-api-get-software|exchanger_cms", re.IGNORECASE),
    "boxexchanger": re.compile(r"boxexchanger|/service/api-docs/_nuxt/_CONFIG\.js", re.IGNORECASE),
    "iexexchanger": re.compile(r"iexexchanger|iEXExchanger initiated", re.IGNORECASE),
    "richexchanger": re.compile(r"richexchanger", re.IGNORECASE),
    "moneytop": re.compile(r"\bmoneytop\b", re.IGNORECASE),
    "exchanger-pro": re.compile(r"exchanger-pro|exchanger_pro", re.IGNORECASE),
    "niceexchanger": re.compile(r"niceexchanger", re.IGNORECASE),
    "oneexchanger": re.compile(r"oneexchanger|one-exchanger", re.IGNORECASE),
    "xchange": re.compile(r"id=[\"']xchange-app[\"']|xchange-script", re.IGNORECASE),
}

# Two hits of the same engine become "name (probable)".
weak_patterns = {
    "premiumexchanger": [
        re.compile(r"\bpremiumbox\b", re.IGNORECASE),
        re.compile(r"\bpn_valuts\b", re.IGNORECASE),
    ],
    "exchanger-cms": [
        re.compile(r"id=[\"']exchanger-app[\"']", re.IGNORECASE),
        re.compile(r"class=[\"'][^\"']*\bexchange-widget\b", re.IGNORECASE),
    ],
    "exchanger-pro": [
        re.compile(r"id=[\"']exchanger-pro[\"']", re.IGNORECASE),
        re.compile(r"data-platform=[\"']exchanger-pro[\"']", re.IGNORECASE),
    ],
    "niceexchanger": [
        re.compile(r"id=[\"']niceexchanger[\"']", re.IGNORECASE),
        re.compile(r"data-script=[\"']niceexchanger[\"']", re.IGNORECASE),
    ],
    "oneexchanger": [
        re.compile(r"id=[\"']oneexchanger[\"']", re.IGNORECASE),
        re.compile(r"data-engine=[\"']oneexchanger[\"']", re.IGNORECASE),
    ],
    "xchange": [
        re.compile(r"id=[\"']xchange-app[\"']", re.IGNORECASE),
        re.compile(r"class=[\"'][^\"']*\bxchange-app\b", re.IGNORECASE),
    ],
    "moneytop": [
        re.compile(r"money-top\.com", re.IGNORECASE),
        re.compile(r"\bmt_exchanger\b", re.IGNORECASE),
    ],
}

generator_aliases = [
    ("premiumexchanger", re.compile(r"premium\s*exchanger", re.IGNORECASE)),
    ("exchanger-cms", re.compile(r"exchanger[\s-]*cms", re.IGNORECASE)),
    ("boxexchanger", re.compile(r"box\s*exchanger", re.IGNORECASE)),
    ("iexexchanger", re.compile(r"iex\s*exchanger", re.IGNORECASE)),
    ("richexchanger", re.compile(r"rich\s*exchanger", re.IGNORECASE)),
    ("moneytop", re.compile(r"money\s*top", re.IGNORECASE)),
    ("exchanger-pro", re.compile(r"exchanger\s*pro", re.IGNORECASE)),
    ("niceexchanger", re.compile(r"nice\s*exchanger", re.IGNORECASE)),
    ("oneexchanger", re.compile(r"one\s*exchanger", re.IGNORECASE)),
    ("xchange", re.compile(r"\bxchange\b", re.IGNORECASE)),
]

api_patterns = {
    "exchanger-cms": ["/public-api-get-software"],
    "boxexchanger": ["/service/api-docs/_nuxt/_CONFIG.js"],
    "iexexchanger": [r"/dist/main\.[a-f0-9]+\.js"],
    "premiumexchanger": ["/premium_script.js"],
}

version_urls = {
    "premiumexchanger": "/premium_script.js",
    "boxexchanger": "/service/api-docs/_nuxt/_CONFIG.js",
    "exchanger-cms": "/public-api-get-software",
}

waf_patterns = {name: re.compile(sig, re.IGNORECASE) for name, sig in waf_sig.items()}


def clean_url(url):
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


class DeadlineReached(Exception):
    pass


def request_timeout(deadline):
    left = deadline - time.time()
    if left <= 0:
        raise DeadlineReached()
    return httpx.Timeout(min(10.0, left), connect=min(20.0, left))


def header_blob(response):
    parts = [str(item.headers) for item in response.history]
    parts.append(str(response.headers))
    return "\n".join(parts)


async def _get(client, url, deadline):
    return await client.get(url, timeout=request_timeout(deadline))


async def is_cloudflare(headers, content):
    blob = f"{headers}\n{content}"
    cf_patterns = [
        r"Ray ID: [0-9a-fA-F]{16}",
        r"cf-chl-bypass",
        r"cf-chl-",
        r"cf-mitigated",
        r"cf_captcha_kind",
        r"<title>.*?(Just a moment|Un momento|Ein Moment|Un instant|Подождите).*?</title>",
        r"(checking your browser|проверка браузера|verificando su navegador|vérification de votre navigateur)",
        r"(DDoS protection by Cloudflare|Cloudflare Ray ID|Cloudflare vérification|Защита Cloudflare)",
    ]
    return any(re.search(pattern, blob, re.IGNORECASE) for pattern in cf_patterns)


def _generator_content(page):
    match = re.search(
        r"<meta[^>]+name=[\"']generator[\"'][^>]+content=[\"']([^\"']+)[\"']",
        page,
        re.IGNORECASE,
    )
    if match:
        return match.group(1)
    match = re.search(
        r"<meta[^>]+content=[\"']([^\"']+)[\"'][^>]+name=[\"']generator[\"']",
        page,
        re.IGNORECASE,
    )
    return match.group(1) if match else ""


def score_platform(headers, content):
    """Return (name, method). Name may end with ' (probable)'."""
    blob = f"{headers}\n{content}"
    generator = _generator_content(content)
    strong = []
    for name, pattern in strong_patterns.items():
        if pattern.search(blob):
            strong.append(name)
    for name, pattern in generator_aliases:
        if generator and pattern.search(generator) and name not in strong:
            strong.append(name)
    if strong:
        return strong[0], "header/content match"

    weak_hits = {}
    for name, patterns in weak_patterns.items():
        hits = sum(1 for pattern in patterns if pattern.search(blob))
        if hits:
            weak_hits[name] = hits
    if weak_hits:
        best = max(weak_hits, key=weak_hits.get)
        if weak_hits[best] >= 2:
            return f"{best} (probable)", "weak html match"
    return "Unknown", "no match"


def platform_base(name):
    return name.removesuffix(" (probable)") if name else name


def extract_version(platform, content):
    if not content:
        return None
    name = platform_base(platform)
    found = None
    if name == "exchanger-cms":
        found = _cms_version(content)
    elif name == "boxexchanger":
        match = re.search(r'APP_VERSION\s*:\s*["\']([^"\']+)["\']', content)
        found = match.group(1) if match else None
    elif name == "premiumexchanger":
        match = re.search(r"/\*\s*version:\s*([0-9][\w.\-]*)\s*\*/", content, re.IGNORECASE)
        if not match:
            match = re.search(
                r"(?:const|var|let)\s+VERSION\s*=\s*[\"']([^\"']+)[\"']",
                content,
            )
        found = match.group(1) if match else None
    elif name == "iexexchanger":
        match = re.search(r'version["\']?\s*[:=]\s*["\'](\d+(?:\.\d+)+)["\']', content, re.IGNORECASE)
        found = match.group(1) if match else None
    if not found:
        return None
    found = found.strip()
    if not re.fullmatch(r"\d+(?:\.\d+){0,3}[\w.\-]{0,12}", found):
        return None
    return found[:50]


def _cms_version(content):
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    for key in ("version", "software_version", "app_version"):
        if data.get(key):
            return str(data[key])
    result = data.get("result")
    if isinstance(result, dict):
        for key in ("version", "software_version"):
            if result.get(key):
                return str(result[key])
    if isinstance(result, list):
        for item in result:
            if isinstance(item, str) and re.fullmatch(r"\d+\.\d+(?:\.\d+)*", item.strip()):
                return item.strip()
            if isinstance(item, dict) and item.get("version"):
                return str(item["version"])
    return None


async def check_api_for_platform(client, url, deadline, page_content=""):
    for platform, endpoints in api_patterns.items():
        if platform == "iexexchanger":
            # The pattern is a script path on the homepage, not a request URL.
            match = re.search(endpoints[0], page_content)
            if not match:
                continue
            try:
                js_url = f"{url.rstrip('/')}{match.group()}"
                js_response = await _get(client, js_url, deadline)
                if js_response.status_code == 200:
                    js_content = js_response.text
                    if "iEXExchanger initiated" in js_content or "License agreement for the iEXExchanger" in js_content:
                        return "iexexchanger", f"API match ({match.group()})", js_content
            except DeadlineReached:
                raise
            except httpx.RequestError as e:
                logging.warning(f"Ошибка при запросе к API {url}: {e}")
            continue

        for endpoint in endpoints:
            try:
                api_url = f"{url.rstrip('/')}{endpoint}"
                response = await _get(client, api_url, deadline)
                if response.status_code != 200:
                    continue

                content = response.text
                if platform == "boxexchanger":
                    match = re.search(r'BASE_URL:"(https?://[^"]+)"', content)
                    if match and clean_url(match.group(1)) == clean_url(url):
                        return "boxexchanger", f"API match ({endpoint})", content

                elif platform == "exchanger-cms":
                    try:
                        data = json.loads(content)
                        if isinstance(data, dict) and isinstance(data.get("result"), list) and len(data["result"]) >= 2:
                            return "exchanger-cms", f"API match ({endpoint})", content
                    except json.JSONDecodeError:
                        continue

                elif platform == "premiumexchanger":
                    if "premium_script.js" in content:
                        return "premiumexchanger", f"API match ({endpoint})", content

            except DeadlineReached:
                raise
            except httpx.RequestError as e:
                logging.warning(f"Ошибка при запросе к API {url}: {e}")
    return "Unknown", "no match", None


async def fetch_url(client, sem, id, url, scan_id, deadline, retries=2):
    """Return (status, changed_rows). status is ok, fail, or defer."""
    if time.time() > deadline:
        return "defer", 0
    url = clean_url(url)
    domain = urlparse(url).netloc
    if not domain:
        logging.warning(f"Пропуск обменника {id}: пустой URL")
        return "fail", 0

    async with sem:
        for attempt in range(retries):
            if time.time() > deadline:
                return "defer", 0
            try:
                response = await _get(client, url, deadline)
                content = response.text
                headers = header_blob(response)
                challenged = await is_cloudflare(headers, content)

                if challenged:
                    logging.info(f"🔒 Cloudflare-заглушка на {url}")
                    proxy_base = cf_proxy()
                    if proxy_base:
                        proxy_url = f"{proxy_base}/{domain}"
                        response = await _get(client, proxy_url, deadline)
                        content = response.text
                        headers = f"{headers}\n{header_blob(response)}"
                        challenged = await is_cloudflare(headers, content)

                waf = "Not used"
                for waf_name, pattern in waf_patterns.items():
                    if pattern.search(headers):
                        waf = waf_name
                        break

                platform, platform_method = score_platform(headers, content)
                version_body = content
                if platform == "Unknown" or platform.endswith(" (probable)"):
                    api_name, api_method, api_body = await check_api_for_platform(client, url, deadline, content)
                    if api_name != "Unknown":
                        platform, platform_method, version_body = api_name, api_method, api_body or content
                version = extract_version(platform, version_body)
                if version is None and platform_base(platform) == "iexexchanger":
                    script = re.search(api_patterns["iexexchanger"][0], content)
                    if script:
                        try:
                            js = await _get(client, f"{url.rstrip('/')}{script.group()}", deadline)
                            if js.status_code == 200:
                                version = extract_version(platform, js.text)
                        except DeadlineReached:
                            raise
                        except httpx.RequestError as exc:
                            logging.warning(f"Ошибка версии {url}: {exc}")
                version_path = version_urls.get(platform_base(platform))
                if version is None and version_path and version_body is content:
                    try:
                        probed = await _get(client, f"{url.rstrip('/')}{version_path}", deadline)
                        if probed.status_code == 200:
                            version = extract_version(platform, probed.text)
                    except DeadlineReached:
                        raise
                    except httpx.RequestError as exc:
                        logging.warning(f"Ошибка версии {url}: {exc}")

                if response.status_code >= 400 and platform == "Unknown" and not challenged:
                    if response.status_code >= 500 or waf == "Not used":
                        logging.warning(f"Пропуск {url}: HTTP {response.status_code}, платформа не найдена")
                        return "fail", 0

                logging.info(
                    f"✅ {url} → WAF: {waf}, Platform: {platform}"
                    f"{' ' + version if version else ''} (via {platform_method})"
                )

                existing_platform, existing_waf, existing_version = await asyncio.to_thread(
                    get_existing_platform_and_waf, id
                )
                changed_rows = 0

                if existing_platform != platform:
                    await asyncio.to_thread(insert_history_add, scan_id, id, "platform", existing_platform, platform)
                    changed_rows += 1
                if existing_waf != waf:
                    await asyncio.to_thread(insert_history_add, scan_id, id, "waf_status", existing_waf, waf)
                    changed_rows += 1
                version_to_store = version
                if not version and existing_platform != platform:
                    version_to_store = ""
                if version_to_store is not None and version_to_store != (existing_version or ""):
                    await asyncio.to_thread(
                        insert_history_add,
                        scan_id,
                        id,
                        "platform_version",
                        existing_version,
                        version_to_store or None,
                    )
                    changed_rows += 1
                await asyncio.to_thread(update_platform_and_waf, id, platform, waf, version_to_store)

                headers_data = {
                    "headers": dict(response.headers),
                    "cookies": {cookie.name: cookie.value for cookie in response.cookies.jar},
                }
                await asyncio.to_thread(update_exchanger_headers, id, headers_data)

                return "ok", changed_rows

            except DeadlineReached:
                return "defer", 0
            except httpx.TimeoutException as e:
                logging.warning(f"⚠️ Таймаут {url}: {e} (попытка {attempt + 1}/{retries})")
            except Exception as e:
                logging.warning(f"⚠️ Ошибка {url}: {type(e).__name__}: {e} (попытка {attempt + 1}/{retries})")

    return "fail", 0


async def _run(scan_id, deadline, chunk_size=50, concurrency=30):
    sem = asyncio.Semaphore(concurrency)
    last_id = await asyncio.to_thread(get_state, "waf")
    total_changed_rows = 0
    processed = 0
    resumed = last_id > 0

    completed = False
    timeout = httpx.Timeout(10.0, connect=20.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        while time.time() < deadline:
            batch = await asyncio.to_thread(
                get_active_exchangers,
                after_id=last_id,
                limit=chunk_size,
                stage="waf",
                max_age_hours=rescan_hours(),
            )
            if not batch:
                completed = True
                last_id = 0
                await asyncio.to_thread(set_state, "waf", 0)
                break
            tasks = [fetch_url(client, sem, id, url, scan_id, deadline) for id, url in batch]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            confirmed = 0
            for (row_id, _), outcome in zip(batch, results):
                if isinstance(outcome, BaseException):
                    logging.warning(f"Обменник {row_id} пропущен: {type(outcome).__name__}: {outcome}")
                    status, changed = "fail", 0
                else:
                    status, changed = outcome
                if status == "defer":
                    break
                # A dead site must not freeze every exchanger after it.
                confirmed += 1
                if status == "ok":
                    total_changed_rows += changed
                else:
                    logging.warning(f"Обменник {row_id} пропущен после ошибок запроса")
            if confirmed == 0:
                break
            processed += confirmed
            last_id = batch[confirmed - 1][0]
            await asyncio.to_thread(set_state, "waf", last_id)

    if not completed:
        await asyncio.to_thread(set_state, "waf", last_id)
    return {
        "processed": processed,
        "changed_rows": total_changed_rows,
        "completed": completed,
        "next_last_id": 0 if completed else last_id,
        "resumed": resumed,
    }


async def _run_wrapper(deadline):
    scan_id = await asyncio.to_thread(insert_history, "Sequential WAF and CMS detect")
    result = {"changed_rows": 0}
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
        f"✅ WAF и платформы: обработано {result['processed']}, изменено {result['changed_rows']}\n"
        f"🔁 Завершено полностью: {result['completed']}\n"
        f"⏳ Время выполнения: {elapsed} сек."
    )
    return result
