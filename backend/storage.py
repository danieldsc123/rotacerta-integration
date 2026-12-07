import os
from pathlib import Path

import psycopg


def connect(*, autocommit=False, connect_timeout=5):
    return psycopg.connect(
        os.environ["DATABASE_URL"],
        password=os.getenv("POSTGRES_PASSWORD"),
        autocommit=autocommit,
        connect_timeout=connect_timeout,
    )


def prepare_schema(conn):
    """Aplica a migração no banco existente sem competir com o outro serviço."""
    migration = Path(__file__).with_name("delivery_queue.sql")
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(743022)")
        migrated = conn.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM pg_attribute
                WHERE attrelid = 'deliveries'::regclass
                  AND attname = 'detail_pending' AND NOT attisdropped
            )
            """
        ).fetchone()[0]
        if not migrated:
            conn.execute(migration.read_text())
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS portal_health (
                singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
                reachable boolean NOT NULL,
                checked_at timestamptz NOT NULL,
                last_success_at timestamptz,
                valid_until timestamptz NOT NULL
            )
            """
        )


def record_portal_health(conn, *, reachable, interval):
    """Registra o resultado da coleta real para consulta pela interface local."""
    conn.execute(
        """
        INSERT INTO portal_health (singleton, reachable, checked_at, last_success_at, valid_until)
        VALUES (true, %s, now(), CASE WHEN %s THEN now() END, now() + %s * interval '1 second')
        ON CONFLICT (singleton) DO UPDATE
        SET reachable = EXCLUDED.reachable, checked_at = EXCLUDED.checked_at,
            last_success_at = COALESCE(EXCLUDED.last_success_at, portal_health.last_success_at),
            valid_until = EXCLUDED.valid_until
        """,
        (reachable, reachable, interval * 2 + 60),
    )
