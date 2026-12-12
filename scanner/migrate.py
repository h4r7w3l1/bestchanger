import psycopg2

from scanner.config import SCHEMA_PATH, database_url


def _statements(sql):
    chunks = []
    for part in sql.split(";"):
        lines = [line for line in part.splitlines() if not line.strip().startswith("--")]
        statement = "\n".join(lines).strip()
        if statement:
            chunks.append(statement)
    return chunks


def migrate():
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = psycopg2.connect(database_url(), connect_timeout=10)
    try:
        with conn:
            with conn.cursor() as cur:
                for statement in _statements(sql):
                    cur.execute(statement)
    finally:
        conn.close()
