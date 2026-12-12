import json
import datetime
import threading
import psycopg2

from scanner.config import database_url

_conn = None
_lock = threading.Lock()


def get_conn():
    global _conn
    if _conn is None or _conn.closed:
        _conn = psycopg2.connect(database_url(), connect_timeout=10)
    return _conn


def _query(sql, params=(), fetch=None):
    global _conn
    with _lock:
        conn = get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                result = None
                if fetch == "one":
                    result = cur.fetchone()
                elif fetch == "all":
                    result = cur.fetchall()
            conn.commit()
            return result
        except Exception:
            try:
                conn.rollback()
            except Exception:
                _conn = None
            raise


def insert_history(scan_name):
    row = _query(
        "INSERT INTO history (scan_name) VALUES (%s) RETURNING id",
        (scan_name,),
        fetch="one",
    )
    return row[0] if row else None


def update_history(scan_id, changed_rows):
    _query(
        "UPDATE history SET end_time = CURRENT_TIMESTAMP, changed_rows = %s WHERE id = %s",
        (changed_rows, scan_id),
    )


def get_existing_exchanger(id):
    return _query(
        "SELECT name, url, reserve, active, bestchange_url FROM exchangers WHERE id = %s",
        (id,),
        fetch="one",
    )


def update_exchanger(id, name, url, reserve, active, bestchange_url):
    _query(
        """
        UPDATE exchangers
        SET name = %s, url = %s, reserve = %s, active = %s, bestchange_url = %s
        WHERE id = %s
        """,
        (name, url, reserve, active, bestchange_url, id),
    )


def insert_exchanger(id, name, url, reserve, active, bestchange_url):
    _query(
        """
        INSERT INTO exchangers (id, name, url, reserve, active, bestchange_url)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO NOTHING
        """,
        (id, name, url, reserve, active, bestchange_url),
    )


def get_existing_rating(exchanger_id):
    return _query(
        """
        SELECT bc_rating, reviews_claim, reviews_closed, reviews_neutral, reviews_positive
        FROM rating
        WHERE exchanger_id = %s
        """,
        (exchanger_id,),
        fetch="one",
    )


def update_rating(id, bc_rating, reviews_claim, reviews_closed, reviews_neutral, reviews_positive):
    _query(
        """
        UPDATE rating
        SET bc_rating = %s, reviews_claim = %s, reviews_closed = %s, reviews_neutral = %s, reviews_positive = %s
        WHERE exchanger_id = %s
        """,
        (bc_rating, reviews_claim, reviews_closed, reviews_neutral, reviews_positive, id),
    )


def insert_rating(id, bc_rating, reviews_claim, reviews_closed, reviews_neutral, reviews_positive):
    _query(
        """
        INSERT INTO rating (exchanger_id, bc_rating, reviews_claim, reviews_closed, reviews_neutral, reviews_positive)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT DO NOTHING
        """,
        (id, bc_rating, reviews_claim, reviews_closed, reviews_neutral, reviews_positive),
    )


def _history_text(value):
    return None if value is None else str(value)


def insert_history_add(scan_id, exchanger_id, field, old_value, new_value):
    timestamp = datetime.datetime.now(datetime.timezone.utc)
    _query(
        """
        WITH added AS (
            INSERT INTO history_add (scan_id, exchanger_id, field, old_value, new_value, timestamp)
            VALUES (%s, %s, %s, %s, %s, %s)
        )
        UPDATE exchangers SET last_updated = %s WHERE id = %s
        """,
        (
            scan_id,
            exchanger_id,
            field,
            _history_text(old_value),
            _history_text(new_value),
            timestamp,
            timestamp,
            exchanger_id,
        ),
    )


def acquire_run(token, ttl_seconds=600):
    """Lease the single-runner row. Same token refreshes it. Another token waits out the lease."""
    row = _query(
        """
        INSERT INTO run_lock (id, locked_until, token)
        VALUES (1, NOW() + make_interval(secs => %s), %s)
        ON CONFLICT (id) DO UPDATE
        SET locked_until = EXCLUDED.locked_until,
            token = EXCLUDED.token
        WHERE run_lock.locked_until < NOW() OR run_lock.token = EXCLUDED.token
        RETURNING token
        """,
        (int(ttl_seconds), token),
        fetch="one",
    )
    return row is not None


def release_run(token):
    _query(
        "UPDATE run_lock SET locked_until = TO_TIMESTAMP(0) WHERE id = 1 AND token = %s",
        (token,),
    )


_CHECKED_AT = {"waf": "waf_checked_at", "dns": "dns_checked_at"}


def get_exchangers(after_id=0, limit=None):
    sql = "SELECT id, url FROM exchangers WHERE id > %s ORDER BY id"
    params = [after_id]
    if limit:
        sql += " LIMIT %s"
        params.append(limit)
    return _query(sql, params, fetch="all") or []


def get_active_exchangers(after_id=0, limit=None, stage=None, max_age_hours=0):
    sql = "SELECT id, url FROM exchangers WHERE active = 1 AND id > %s"
    params = [after_id]
    column = _CHECKED_AT.get(stage)
    if column and max_age_hours:
        sql += f" AND ({column} IS NULL OR {column} < NOW() - make_interval(hours => %s))"
        params.append(int(max_age_hours))
    sql += " ORDER BY id"
    if limit:
        sql += " LIMIT %s"
        params.append(limit)
    return _query(sql, params, fetch="all") or []


def get_existing_platform_and_waf(exchanger_id):
    row = _query(
        "SELECT platform, waf_status, platform_version FROM exchangers WHERE id = %s",
        (exchanger_id,),
        fetch="one",
    )
    return row if row else ("Unknown", "Not used", None)


def update_platform_and_waf(id, platform, waf_status, platform_version=None):
    if platform_version is None:
        _query(
            """
            UPDATE exchangers
            SET platform = %s, waf_status = %s, waf_checked_at = CURRENT_TIMESTAMP
            WHERE id = %s
            """,
            (platform, waf_status, id),
        )
        return
    stored = platform_version[:50] or None
    _query(
        """
        UPDATE exchangers
        SET platform = %s, waf_status = %s, platform_version = %s, waf_checked_at = CURRENT_TIMESTAMP
        WHERE id = %s
        """,
        (platform, waf_status, stored, id),
    )


def mark_checked(exchanger_id, stage):
    column = _CHECKED_AT[stage]
    _query(
        f"UPDATE exchangers SET {column} = CURRENT_TIMESTAMP WHERE id = %s",
        (exchanger_id,),
    )


def update_exchanger_headers(exchanger_id, headers_data):
    _query(
        "UPDATE exchangers SET headers = %s::jsonb WHERE id = %s",
        (json.dumps(headers_data), exchanger_id),
    )


def insert_dns_record(exchanger_id, record_type, record_value):
    _query(
        """
        INSERT INTO dns_records (exchanger_id, record_type, record_value)
        VALUES (%s, %s, %s)
        ON CONFLICT DO NOTHING
        """,
        (exchanger_id, record_type, record_value),
    )


def get_existing_dns_and_asn(exchanger_id):
    return _query(
        "SELECT record_type, record_value FROM dns_records WHERE exchanger_id = %s",
        (exchanger_id,),
        fetch="all",
    ) or []


def insert_asn_record(exchanger_id, asn):
    insert_dns_record(exchanger_id, "ASN", asn)


def get_state(stage):
    row = _query(
        "SELECT last_id FROM scan_state WHERE stage = %s",
        (stage,),
        fetch="one",
    )
    return row[0] if row else 0


def set_state(stage, last_id):
    _query(
        """
        INSERT INTO scan_state (stage, last_id, updated_at)
        VALUES (%s, %s, CURRENT_TIMESTAMP)
        ON CONFLICT (stage) DO UPDATE
        SET last_id = EXCLUDED.last_id, updated_at = CURRENT_TIMESTAMP
        """,
        (stage, last_id),
    )
