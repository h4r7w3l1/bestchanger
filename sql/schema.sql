CREATE TABLE IF NOT EXISTS exchangers (
    id INT PRIMARY KEY,
    name TEXT,
    url TEXT,
    reserve BIGINT,
    active INT,
    bestchange_url TEXT,
    last_updated TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    platform VARCHAR(255),
    waf_status VARCHAR(255),
    headers JSONB
);

CREATE TABLE IF NOT EXISTS history (
    id SERIAL PRIMARY KEY,
    scan_name VARCHAR(255),
    changed_rows INT,
    start_time TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    end_time TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS history_add (
    id SERIAL PRIMARY KEY,
    scan_id INT REFERENCES history(id),
    exchanger_id INT REFERENCES exchangers(id),
    field VARCHAR(255),
    old_value TEXT,
    new_value TEXT,
    timestamp TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS rating (
    id SERIAL PRIMARY KEY,
    exchanger_id INT NOT NULL UNIQUE REFERENCES exchangers(id) ON DELETE CASCADE,
    bc_rating INT,
    reviews_claim INT,
    reviews_closed INT,
    reviews_neutral INT,
    reviews_positive INT
);

CREATE TABLE IF NOT EXISTS dns_records (
    id SERIAL PRIMARY KEY,
    exchanger_id INT NOT NULL REFERENCES exchangers(id) ON DELETE CASCADE,
    record_type VARCHAR(10) NOT NULL,
    record_value TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (exchanger_id, record_type, record_value)
);

CREATE TABLE IF NOT EXISTS scan_state (
    stage VARCHAR(32) PRIMARY KEY,
    last_id INT NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_history_add_scan ON history_add(scan_id);
DROP INDEX IF EXISTS idx_rating_exchanger;

ALTER TABLE exchangers ALTER COLUMN name TYPE TEXT;
ALTER TABLE exchangers ALTER COLUMN url TYPE TEXT;
ALTER TABLE exchangers ALTER COLUMN bestchange_url TYPE TEXT;

ALTER TABLE exchangers ADD COLUMN IF NOT EXISTS platform_version VARCHAR(50);
ALTER TABLE exchangers ADD COLUMN IF NOT EXISTS waf_checked_at TIMESTAMPTZ;
ALTER TABLE exchangers ADD COLUMN IF NOT EXISTS dns_checked_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS run_lock (
    id INT PRIMARY KEY,
    locked_until TIMESTAMPTZ NOT NULL,
    token TEXT NOT NULL
);

ALTER TABLE exchangers ENABLE ROW LEVEL SECURITY;
ALTER TABLE history ENABLE ROW LEVEL SECURITY;
ALTER TABLE history_add ENABLE ROW LEVEL SECURITY;
ALTER TABLE rating ENABLE ROW LEVEL SECURITY;
ALTER TABLE dns_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE scan_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE run_lock ENABLE ROW LEVEL SECURITY;
