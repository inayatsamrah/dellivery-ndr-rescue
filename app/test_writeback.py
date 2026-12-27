import uuid
import sqlite3
import tempfile
from pathlib import Path

import app.database as database
from app.services.writeback import execute_write


class FakeTMSClient:
    def __init__(self):
        self.calls = 0

    def create_reattempt(self, **kwargs):
        self.calls += 1
        return {
            "status": "booked",
            "booking_id": "TEST-BOOKING-001",
        }


def main():
    original_path = database.DB_PATH

    with tempfile.TemporaryDirectory() as temp_dir:
        test_path = Path(temp_dir) / "test_ndr.db"

        # Copy the current database into a temporary test database.
        source = sqlite3.connect(str(original_path))
        destination = sqlite3.connect(str(test_path))

        try:
            source.backup(destination)
        finally:
            source.close()
            destination.close()

        database.DB_PATH = test_path

        try:
            database.initialize_database()

            connection = database.get_connection()
            try:
                row = connection.execute(
                    "SELECT ndr_id, awb FROM ndr_cases LIMIT 1"
                ).fetchone()

                if not row:
                    raise RuntimeError("No NDR records found in test database.")

                ndr_id = row["ndr_id"]
                test_awb = row["awb"]
            finally:
                connection.close()

            fake_tms = FakeTMSClient()

            payload = {
                "date": "2026-12-28",
                "slot": "10:00-14:00",
                "note": "Customer confirmed test reattempt",
            }

            print("Sending first test request...")

            test_tenant = f"test-tenant-{uuid.uuid4().hex}"

            first = execute_write(
                tms_client=fake_tms,
                tenant_id=test_tenant,
                ndr_id=ndr_id,
                awb=test_awb,
                action="reattempt",
                payload=payload,
                confirmed=True,
            )

            print("First result:", first["status"])

            print("Sending identical second request...")

            second = execute_write(
                tms_client=fake_tms,
                tenant_id=test_tenant,
                ndr_id=ndr_id,
                awb=test_awb,
                action="reattempt",
                payload=payload,
                confirmed=True,
            )

            print("Second result:", second["status"])
            print("Fake TMS calls:", fake_tms.calls)

            connection = database.get_connection()
            try:
                write_count = connection.execute(
                    "SELECT COUNT(*) FROM write_actions WHERE tenant_id = ?",
                    (test_tenant,),
                ).fetchone()[0]

                timeline_count = connection.execute(
                    "SELECT COUNT(*) FROM timeline_events"
                ).fetchone()[0]
            finally:
                connection.close()

            print("Recorded write actions:", write_count)
            print("Timeline events:", timeline_count)

            assert first["status"] == "succeeded"
            assert second["status"] == "succeeded"
            assert fake_tms.calls == 1
            assert write_count == 1
            assert timeline_count >= 1

            print("\nWRITE-BACK DUPLICATE TEST: PASSED")

        finally:
            database.DB_PATH = original_path


if __name__ == "__main__":
    main()