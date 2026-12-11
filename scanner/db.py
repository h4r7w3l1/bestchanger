import os
import json
import datetime
import psycopg2

DATABASE_URL = os.getenv("DATABASE_URL")

_conn = None


def get_conn():
    global _conn
    if _conn is None or _conn.closed:
        if not DATABASE_URL:
            raise RuntimeError("DATABASE_URL is not set")
        _conn = psycopg2.connect(DATABASE_URL, connect_timeout=10)
    return _conn


def _query(sql, params=(), fetch=None):
    conn = get_conn()
    with conn.cursor() as cur:
        cur.execute(sql, params)
        result = None
        if fetch == "one":
            result = cur.fetchone()
        elif fetch == "all":
            result = cur.fetchall()
        conn.commit()
    return result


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


def insert_history_add(scan_id, exchanger_id, field, old_value, new_value):
    timestamp = datetime.datetime.now(datetime.timezone.utc)
    _query(
        """
        INSERT INTO history_add (scan_id, exchanger_id, field, old_value, new_value, timestamp)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (scan_id, exchanger_id, field, str(old_value), str(new_value), timestamp),
    )
    _query(
        "UPDATE exchangers SET last_updated = %s WHERE id = %s",
        (timestamp, exchanger_id),
    )


def count_history_changes(scan_id):
    row = _query(
        "SELECT COUNT(*) FROM history_add WHERE scan_id = %s",
        (scan_id,),
        fetch="one",
    )
    return row[0] if row else 0


def get_exchangers(after_id=0, limit=None):
    sql = "SELECT id, url FROM exchangers WHERE id > %s ORDER BY id"
    params = [after_id]
    if limit:
        sql += " LIMIT %s"
        params.append(limit)
    return _query(sql, params, fetch="all") or []


def get_existing_platform_and_waf(exchanger_id):
    row = _query(
        "SELECT platform, waf_status FROM exchangers WHERE id = %s",
        (exchanger_id,),
        fetch="one",
    )
    return row if row else ("Unknown", "Not used")


def update_platform_and_waf(id, platform, waf_status):
    _query(
        "UPDATE exchangers SET platform = %s, waf_status = %s WHERE id = %s",
        (platform, waf_status, id),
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
