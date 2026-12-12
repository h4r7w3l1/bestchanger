from urllib.parse import urlparse

import pytest

from scanner.config import database_url
from scanner.db import (
    acquire_run,
    get_active_exchangers,
    get_existing_platform_and_waf,
    insert_exchanger,
    insert_history,
    insert_history_add,
    mark_checked,
    release_run,
    update_platform_and_waf,
    _query,
)
from scanner.migrate import migrate

ACTIVE = 910001
INACTIVE = 910002


def _local_database():
    host = urlparse(database_url()).hostname
    return host in {"127.0.0.1", "localhost", "::1"}


def test_localhost_inside_the_password_is_not_a_local_database(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://user:localhost@db.example:5432/bestchanger",
    )
    monkeypatch.delenv("VERCEL", raising=False)
    assert _local_database() is False


pytestmark = pytest.mark.skipif(
    not _local_database(),
    reason="database tests run only against localhost",
)


def _cleanup():
    _query("DELETE FROM exchangers WHERE id IN (%s, %s)", (ACTIVE, INACTIVE))


@pytest.fixture
def rows():
    migrate()
    _cleanup()
    insert_exchanger(ACTIVE, "active", "https://active.example", 0, 1, "")
    insert_exchanger(INACTIVE, "inactive", "https://inactive.example", 0, 0, "")
    yield
    _cleanup()


def test_schema_applies_twice():
    migrate()
    migrate()


def test_active_filter_and_version(rows):
    found = [row[0] for row in get_active_exchangers(after_id=ACTIVE - 1)]
    assert ACTIVE in found
    assert INACTIVE not in found

    update_platform_and_waf(ACTIVE, "premiumexchanger", "Cloudflare", "2.7")
    platform, waf, version = get_existing_platform_and_waf(ACTIVE)
    assert (platform, waf, version) == ("premiumexchanger", "Cloudflare", "2.7")

    mark_checked(ACTIVE, "waf")
    fresh = [row[0] for row in get_active_exchangers(after_id=ACTIVE - 1, stage="waf", max_age_hours=24)]
    assert ACTIVE not in fresh


def test_history_add_keeps_null_and_touches_exchanger(rows):
    scan_id = insert_history("test")
    before = _query("SELECT last_updated FROM exchangers WHERE id = %s", (ACTIVE,), fetch="one")[0]
    try:
        insert_history_add(scan_id, ACTIVE, "platform_version", None, None)
        old, new = _query(
            "SELECT old_value, new_value FROM history_add WHERE scan_id = %s",
            (scan_id,),
            fetch="one",
        )
        assert old is None and new is None
        updated = _query("SELECT last_updated FROM exchangers WHERE id = %s", (ACTIVE,), fetch="one")[0]
        assert updated > before
    finally:
        _query("DELETE FROM history_add WHERE scan_id = %s", (scan_id,))
        _query("DELETE FROM history WHERE id = %s", (scan_id,))


def test_run_lock_rejects_a_second_token():
    migrate()
    release_run("a")
    release_run("b")
    assert acquire_run("a")
    assert acquire_run("a")
    assert not acquire_run("b")
    release_run("a")
    assert acquire_run("b")
    release_run("b")
