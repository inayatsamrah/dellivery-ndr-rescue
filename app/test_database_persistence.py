
import tempfile
from pathlib import Path

from app.database import initialize_database, get_connection


def main():

    print("Starting database persistence test...")

    with tempfile.TemporaryDirectory() as temp_dir:

        test_db = Path(temp_dir) / "persistence_test.db"

        # Initialize isolated test database.
        initialize_database(test_db)

        # Insert a test record.
        connection = get_connection(test_db)

        connection.execute(
            """
            INSERT INTO ndr_cases (
                ndr_id,
                awb,
                brand,
                reason_code,
                attempt_no,
                attempted_at,
                payment_mode,
                cod_amount,
                customer_name,
                customer_phone,
                address_line1,
                city,
                pincode,
                items_json,
                imported_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "TEST-NDR-001",
                "TEST-AWB-001",
                "TEST-BRAND",
                "CUSTOMER_NOT_REACHABLE",
                1,
                "2026-12-25T00:00:00Z",
                "COD",
                500.0,
                "Test Customer",
                "0000000000",
                "Test Address",
                "Test City",
                "400001",
                "[]",
                "2026-12-25T00:00:00Z",
            ),
        )

        connection.commit()
        connection.close()

        print("First database connection closed.")

        # Open a completely new connection.
        connection = get_connection(test_db)

        result = connection.execute(
            """
            SELECT ndr_id, customer_name
            FROM ndr_cases
            WHERE ndr_id = ?
            """,
            ("TEST-NDR-001",),
        ).fetchone()

        columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(ndr_cases)"
            )
        }

        connection.close()

        assert result is not None
        assert result["ndr_id"] == "TEST-NDR-001"
        assert result["customer_name"] == "Test Customer"
        assert "raw_event_json" not in columns

        print("Reopened database connection successfully.")
        print("Persisted record verified.")
        print("Redundant raw_event_json column absent.")
        print("\nDATABASE PERSISTENCE TEST PASSED")


if __name__ == "__main__":
    main()
