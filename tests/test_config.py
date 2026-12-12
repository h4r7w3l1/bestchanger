import pytest

from scanner import config


def test_rescan_hours(monkeypatch):
    monkeypatch.delenv("RESCAN_HOURS", raising=False)
    assert config.rescan_hours() == 0
    monkeypatch.setenv("RESCAN_HOURS", "24")
    assert config.rescan_hours() == 24
    monkeypatch.setenv("RESCAN_HOURS", "nope")
    assert config.rescan_hours() == 0


def test_local_database_url_when_unset(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    assert config.database_url() == config.LOCAL_DATABASE_URL


def test_database_url_required_on_vercel(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        config.database_url()


def test_changers_url_uses_key(monkeypatch):
    monkeypatch.setenv("BESTCHANGE_API_KEY", "test-key")
    url = config.changers_url()
    assert url == "https://bestchange.app/v2/test-key/changers/ru"


def test_write_env_fills_secret_without_touching_repo_env(tmp_path, monkeypatch):
    for name in ("BESTCHANGE_API_KEY", "DATABASE_URL", "RUN_SECRET"):
        monkeypatch.delenv(name, raising=False)
    env_path = tmp_path / ".env"
    env_path.write_text('BESTCHANGE_API_KEY="test-key"\nDB_HOST=old\n', encoding="utf-8")
    monkeypatch.setattr(config, "ENV_PATH", env_path)
    ok, report = config.write_env()
    text = env_path.read_text(encoding="utf-8")
    assert ok
    assert "BESTCHANGE_API_KEY: set" in report
    assert "RUN_SECRET: generated" in report
    assert "DB_HOST" not in text
    assert "BESTCHANGE_API_KEY=test-key" in text
    assert "RUN_SECRET=" in text
    secret = [line for line in text.splitlines() if line.startswith("RUN_SECRET=")][0]
    assert len(secret.split("=", 1)[1]) >= 32
