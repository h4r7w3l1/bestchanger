CREATE TABLE IF NOT EXISTS exchangers (
    id INT PRIMARY KEY,
    name VARCHAR(255),
    url VARCHAR(255),
    reserve BIGINT,
    active INT,
    bestchange_url VARCHAR(255),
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
    old_value VARCHAR(255),
    new_value VARCHAR(255),
    timestamp TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS rating (
    id SERIAL PRIMARY KEY,
    exchanger_id INT REFERENCES exchangers(id),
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
    record_value VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (exchanger_id, record_value)
);

CREATE TABLE IF NOT EXISTS scan_state (
    stage VARCHAR(32) PRIMARY KEY,
    last_id INT NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_history_add_scan ON history_add(scan_id);
CREATE INDEX IF NOT EXISTS idx_dns_records_exchanger ON dns_records(exchanger_id);
CREATE INDEX IF NOT EXISTS idx_rating_exchanger ON rating(exchanger_id);
