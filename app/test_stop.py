
import os
import hmac
import hashlib
import tempfile
from pathlib import Path
from unittest.mock import patch

import app.database as database
import app.services.orchestrator as orchestrator


class FakeTMSClient:
    """Fake client: never connects to the real TMS."""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        pass


def main():
    print("Starting STOP safety test...")

    with tempfile.TemporaryDirectory() as temp_dir:
        test_db = Path(temp_dir) / "stop_test.db"

        # Create an isolated test database.
        database.initialize_database(test_db)

        connection = database.get_connection(test_db)

        try:
            connection.execute(
                """
                INSERT INTO ndr_cases (
                    ndr_id, awb, brand, reason_code,
                    attempt_no, attempted_at, payment_mode,
                    cod_amount, customer_name, customer_phone,
                    preferred_language, address_line1, city,
                    pincode, items_json, imported_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "TEST-STOP-001",
                    "TEST-AWB-001",
                    "TEST-BRAND",
                    "CUSTOMER_NOT_REACHABLE",
                    1,
                    "2026-12-27T00:00:00Z",
                    "COD",
                    500.0,
                    "Test Customer",
                    "9999999999",
                    "en",
                    "Test Address",
                    "Test City",
                    "400001",
                    "[]",
                    "2026-12-27T00:00:00Z",
                ),
            )

            connection.execute(
                """
                INSERT INTO conversations (
                    conversation_id, ndr_id, awb,
                    language, state, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "TEST-CONV-001",
                    "TEST-STOP-001",
                    "TEST-AWB-001",
                    "en",
                    "waiting_for_reply",
                    "2026-12-27T00:00:00Z",
                    "2026-12-27T00:00:00Z",
                ),
            )

            connection.commit()

        finally:
            connection.close()

        # Test-only credentials. Never use real credentials here.
        test_secret = "test-only-secret"
        test_tenant = "test-tenant"

        fake_write_calls = []

        # Simulate an uncertain TMS outcome.
        # No real TMS request is made.
        def fake_execute_write(**kwargs):
            fake_write_calls.append(kwargs)
            return {"status": "unknown"}

        # Route all orchestrator database access to the temporary DB.
        with (
            patch.object(
                orchestrator,
                "get_connection",
                lambda: database.get_connection(test_db),
            ),
            patch.object(
                orchestrator,
                "TMSClient",
                FakeTMSClient,
            ),
            patch.object(
                orchestrator,
                "execute_write",
                fake_execute_write,
            ),
            patch.dict(
                os.environ,
                {
                    "SUPPRESSION_HMAC_KEY": test_secret,
                    "TMS_TENANT_ID": test_tenant,
                },
            ),
        ):
            # First message: customer requests STOP.
            result = orchestrator.handle_message(
                "TEST-CONV-001",
                "STOP",
            )

            # Second message: customer tries to continue the conversation.
            second_result = orchestrator.handle_message(
                "TEST-CONV-001",
                "Where is my order?",
            )

        # Read and verify the isolated database.
        connection = database.get_connection(test_db)

        try:
            suppression = connection.execute(
                """
                SELECT phone_hash, tms_sync_status
                FROM customer_suppressions
                """
            ).fetchone()

            conversation = connection.execute(
                """
                SELECT state, intent
                FROM conversations
                WHERE conversation_id = ?
                """,
                ("TEST-CONV-001",),
            ).fetchone()

            timeline_count = connection.execute(
                """
                SELECT COUNT(*)
                FROM timeline_events
                WHERE ndr_id = ?
                  AND event_type = 'customer_opt_out'
                """,
                ("TEST-STOP-001",),
            ).fetchone()[0]

        finally:
            connection.close()

        # Verify HMAC phone hashing.
        expected_hash = hmac.new(
            test_secret.encode("utf-8"),
            b"9999999999",
            hashlib.sha256,
        ).hexdigest()

        assert suppression is not None
        assert suppression["phone_hash"] == expected_hash
        assert suppression["phone_hash"] != "9999999999"

        # STOP must be recorded even when TMS outcome is unknown.
        assert result["status"] == "opt_out_recorded"
        assert result["intent"] == "opt_out"
        assert result["allow_send"] is True
        assert result["suppressed"] is True
        assert result["reply"] is not None
        assert result["tms_sync_status"] == "failed"

        # Local suppression must remain active.
        assert suppression["tms_sync_status"] == "failed"
        assert conversation["state"] == "closed"
        assert conversation["intent"] == "opt_out"

        # Timeline must record the STOP event.
        assert timeline_count == 1

        # The second message must be blocked.
        assert second_result["status"] == "suppressed"
        assert second_result["allow_send"] is False
        assert second_result["reply"] is None

        # Only the first STOP should attempt a TMS write.
        assert len(fake_write_calls) == 1

        print("STOP intent detected.")
        print("Customer suppression recorded.")
        print("Phone stored as HMAC hash.")
        print("Conversation closed.")
        print("Timeline event recorded.")
        print("TMS failure/unknown outcome simulated.")
        print("Customer remains blocked after TMS failure.")
        print("No second TMS write attempted.")
        print("Customer reply:", result["reply"])
        print("\nSTOP SAFETY TEST PASSED")


if __name__ == "__main__":
    main()
