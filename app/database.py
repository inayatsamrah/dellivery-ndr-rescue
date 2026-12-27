
import sqlite3
from pathlib import Path
from datetime import datetime, timezone


ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "ndr_rescue.db"


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def get_connection(db_path=DB_PATH):
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(db_path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA busy_timeout = 30000")

    return connection


def initialize_database(db_path=DB_PATH):

    connection = get_connection(db_path)

    try:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS ndr_cases (
                ndr_id TEXT PRIMARY KEY,
                awb TEXT NOT NULL,
                brand TEXT NOT NULL,
                reason_code TEXT NOT NULL,
                courier_remark TEXT,
                attempt_no INTEGER,
                attempted_at TEXT,
                payment_mode TEXT,
                cod_amount REAL,
                customer_name TEXT NOT NULL,
                customer_phone TEXT NOT NULL,
                preferred_language TEXT,
                address_line1 TEXT NOT NULL,
                city TEXT NOT NULL,
                pincode TEXT NOT NULL,
                items_json TEXT NOT NULL,
                imported_at TEXT NOT NULL
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS import_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_file TEXT NOT NULL,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                records_read INTEGER DEFAULT 0,
                inserted_count INTEGER DEFAULT 0,
                skipped_count INTEGER DEFAULT 0,
                status TEXT NOT NULL,
                error_message TEXT
            )
        """)

        # Migrate the existing database if raw_event_json is present.

        columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(ndr_cases)"
            )
        }

        if "raw_event_json" in columns:

            print("Migrating existing NDR database...")

            connection.execute("BEGIN")

            connection.execute(
                "DROP TABLE IF EXISTS ndr_cases_new"
            )

            connection.execute("""
                CREATE TABLE ndr_cases_new (
                    ndr_id TEXT PRIMARY KEY,
                    awb TEXT NOT NULL,
                    brand TEXT NOT NULL,
                    reason_code TEXT NOT NULL,
                    courier_remark TEXT,
                    attempt_no INTEGER,
                    attempted_at TEXT,
                    payment_mode TEXT,
                    cod_amount REAL,
                    customer_name TEXT NOT NULL,
                    customer_phone TEXT NOT NULL,
                    preferred_language TEXT,
                    address_line1 TEXT NOT NULL,
                    city TEXT NOT NULL,
                    pincode TEXT NOT NULL,
                    items_json TEXT NOT NULL,
                    imported_at TEXT NOT NULL
                )
            """)

            connection.execute("""
                INSERT INTO ndr_cases_new (
                    ndr_id,
                    awb,
                    brand,
                    reason_code,
                    courier_remark,
                    attempt_no,
                    attempted_at,
                    payment_mode,
                    cod_amount,
                    customer_name,
                    customer_phone,
                    preferred_language,
                    address_line1,
                    city,
                    pincode,
                    items_json,
                    imported_at
                )
                SELECT
                    ndr_id,
                    awb,
                    brand,
                    reason_code,
                    courier_remark,
                    attempt_no,
                    attempted_at,
                    payment_mode,
                    cod_amount,
                    customer_name,
                    customer_phone,
                    preferred_language,
                    address_line1,
                    city,
                    pincode,
                    items_json,
                    imported_at
                FROM ndr_cases
            """)

            connection.execute("DROP TABLE ndr_cases")

            connection.execute("""
                ALTER TABLE ndr_cases_new
                RENAME TO ndr_cases
            """)

            connection.commit()

            print("NDR database migration completed.")

        # Existing indexes.

        connection.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_ndr_awb
            ON ndr_cases(awb)
        """)

        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_ndr_reason
            ON ndr_cases(reason_code)
        """)

        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_ndr_attempted
            ON ndr_cases(attempted_at)
        """)

        # TMS write-action records.
        # The action is saved BEFORE making the TMS request.

        connection.execute("""
            CREATE TABLE IF NOT EXISTS write_actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL,
                ndr_id TEXT NOT NULL,
                awb TEXT NOT NULL,
                action TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (
                        status IN (
                            'pending',
                            'succeeded',
                            'failed',
                            'unknown'
                        )
                    ),
                response_json TEXT,
                error_message TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,

                FOREIGN KEY (ndr_id)
                    REFERENCES ndr_cases(ndr_id)
            )
        """)

        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_write_actions_ndr
            ON write_actions(ndr_id)
        """)

        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_write_actions_status
            ON write_actions(status)
        """)

        # Prevent another reattempt for the same NDR while
        # the previous attempt is pending, unknown or successful.

        connection.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_active_reattempt
            ON write_actions(tenant_id, ndr_id)
            WHERE action = 'reattempt'
              AND status IN ('pending', 'unknown', 'succeeded')
        """)

                # Customer conversation state.
        # Store state and collected details separately from NDR records.

        connection.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                conversation_id TEXT PRIMARY KEY,
                ndr_id TEXT NOT NULL,
                awb TEXT NOT NULL,
                channel TEXT NOT NULL DEFAULT 'eval',
                language TEXT,
                state TEXT NOT NULL DEFAULT 'waiting_for_reply'
                    CHECK (
                        state IN (
                            'waiting_for_reply',
                            'collecting_details',
                            'awaiting_confirmation',
                            'ready_to_write',
                            'closed',
                            'handed_to_ops'
                        )
                    ),
                intent TEXT,
                collected_details_json TEXT NOT NULL DEFAULT '{}',
                confirmation_received INTEGER NOT NULL DEFAULT 0
                    CHECK (confirmation_received IN (0, 1)),
                reminder_sent INTEGER NOT NULL DEFAULT 0
                    CHECK (reminder_sent IN (0, 1)),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,

                FOREIGN KEY (ndr_id)
                    REFERENCES ndr_cases(ndr_id)
            )
        """)

        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_conversations_ndr
            ON conversations(ndr_id)
        """)

        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_conversations_state
            ON conversations(state)
        """)
        # NDR event timeline.
        # details_json must contain sanitized details, not raw PII.

        connection.execute("""
            CREATE TABLE IF NOT EXISTS timeline_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ndr_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                details_json TEXT,
                created_at TEXT NOT NULL,

                FOREIGN KEY (ndr_id)
                    REFERENCES ndr_cases(ndr_id)
            )
        """)

        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_timeline_ndr
            ON timeline_events(ndr_id, created_at)
        """)

        # Customer-wide STOP suppression.
        # Store only an HMAC of the normalized phone number.
        connection.execute("""
            CREATE TABLE IF NOT EXISTS customer_suppressions (
                phone_hash TEXT PRIMARY KEY,
                source_ndr_id TEXT,
                created_at TEXT NOT NULL,
                tms_sync_status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (
                        tms_sync_status IN (
                            'pending',
                            'succeeded',
                            'failed'
                        )
                    )
            )
        """)
        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()

    return Path(db_path)