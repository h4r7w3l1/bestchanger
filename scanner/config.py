import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
SCHEMA_PATH = ROOT / "sql" / "schema.sql"

API_HOST = "https://bestchange.app"
TIME_BUDGET = 270
LOCAL_DATABASE_URL = "postgresql://bestchanger:bestchanger@127.0.0.1:5432/bestchanger"

_OPTIONAL = ("TELEGRAM_BOT_TOKEN", "CHAT_ID", "PROXY", "CF_PROXY")


def _load_dotenv():
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    if ENV_PATH.is_file():
        load_dotenv(ENV_PATH)


def _clean(value):
    if value is None:
        return ""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value


def _parse_env(text):
    found = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, raw = stripped.split("=", 1)
        found[key.strip()] = _clean(raw)
    return found


_load_dotenv()


def get(name):
    return _clean(os.environ.get(name))


def on_vercel():
    return bool(os.environ.get("VERCEL"))


def database_url():
    url = get("DATABASE_URL")
    if url:
        return url
    if on_vercel():
        raise RuntimeError("DATABASE_URL is required on Vercel")
    return LOCAL_DATABASE_URL


def bestchange_api_key():
    key = get("BESTCHANGE_API_KEY")
    if not key:
        raise RuntimeError("BESTCHANGE_API_KEY is required")
    return key


def changers_url():
    return f"{API_HOST}/v2/{bestchange_api_key()}/changers/ru"


def proxy():
    return get("PROXY") or None


def cf_proxy():
    return get("CF_PROXY") or None


def telegram():
    token = get("TELEGRAM_BOT_TOKEN")
    chat = get("CHAT_ID")
    if token and chat:
        return token, chat
    return None


def run_secret():
    return get("RUN_SECRET")


def rescan_hours():
    raw = get("RESCAN_HOURS")
    if not raw:
        return 0
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


def _format_env(values):
    lines = [
        f"BESTCHANGE_API_KEY={values.get('BESTCHANGE_API_KEY', '')}",
        f"DATABASE_URL={values['DATABASE_URL']}",
        f"RUN_SECRET={values['RUN_SECRET']}",
        "",
    ]
    for name in _OPTIONAL:
        value = values.get(name, "")
        if value:
            lines.append(f"{name}={value}")
        else:
            lines.append(f"# {name}=")
    hours = values.get("RESCAN_HOURS", "")
    lines.append(f"RESCAN_HOURS={hours}" if hours else "# RESCAN_HOURS=24")
    lines.append("")
    return "\n".join(lines)


def write_env():
    """Rewrite .env to the current contract. Keeps secrets already on disk."""
    existing = {}
    if ENV_PATH.is_file():
        existing = _parse_env(ENV_PATH.read_text(encoding="utf-8"))

    values = {}
    report = []

    key = existing.get("BESTCHANGE_API_KEY", "")
    values["BESTCHANGE_API_KEY"] = key
    report.append("BESTCHANGE_API_KEY: set" if key else "BESTCHANGE_API_KEY: empty, fill it in .env")

    database = existing.get("DATABASE_URL", "")
    if database:
        values["DATABASE_URL"] = database
        report.append("DATABASE_URL: kept")
    else:
        values["DATABASE_URL"] = LOCAL_DATABASE_URL
        report.append("DATABASE_URL: filled with local Postgres")

    secret = existing.get("RUN_SECRET", "")
    if secret:
        values["RUN_SECRET"] = secret
        report.append("RUN_SECRET: kept")
    else:
        values["RUN_SECRET"] = secrets.token_urlsafe(32)
        report.append("RUN_SECRET: generated")

    for name in _OPTIONAL:
        if existing.get(name):
            values[name] = existing[name]
    if existing.get("RESCAN_HOURS"):
        values["RESCAN_HOURS"] = existing["RESCAN_HOURS"]

    ENV_PATH.write_text(_format_env(values), encoding="utf-8")
    try:
        ENV_PATH.chmod(0o600)
    except OSError:
        pass
    _load_dotenv()
    for name, value in values.items():
        os.environ[name] = value
    return key != "", report
