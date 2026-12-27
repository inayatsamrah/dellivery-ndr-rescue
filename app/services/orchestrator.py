
import hashlib
import hmac
import os
import re
from pathlib import Path

from dotenv import load_dotenv

from app.database import get_connection, utc_now
from app.conversation_engine import detect_intent
from app.services.replies import get_stop_reply
from app.services.writeback import execute_write
from app.tms_client import TMSClient


ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def handle_message(conversation_id, text):
    """Handle an incoming customer message. STOP is implemented first."""

    if not conversation_id:
        raise ValueError("conversation_id is required.")

    intent = detect_intent(text)

    connection = get_connection()

    try:
        conversation = connection.execute(
            """
            SELECT
                c.conversation_id,
                c.ndr_id,
                c.awb,
                c.language,
                n.customer_phone,
                n.preferred_language
            FROM conversations c
            JOIN ndr_cases n ON n.ndr_id = c.ndr_id
            WHERE c.conversation_id = ?
            """,
            (conversation_id,),
        ).fetchone()
    finally:
        connection.close()

    if not conversation:
        raise ValueError("Conversation not found.")

    phone = re.sub(
        r"\D",
        "",
        conversation["customer_phone"] or ""
    )

    secret = os.getenv("SUPPRESSION_HMAC_KEY", "")
    tenant_id = os.getenv("TMS_TENANT_ID", "")

    if not phone:
        raise ValueError("Customer phone number is missing.")

    if not secret:
        raise RuntimeError(
            "SUPPRESSION_HMAC_KEY is not configured."
        )

    if not tenant_id:
        raise RuntimeError(
            "TMS_TENANT_ID is not configured."
        )

    phone_hash = hmac.new(
        secret.encode("utf-8"),
        phone.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    language = (
        conversation["language"]
        or conversation["preferred_language"]
        or "en"
    )

    connection = get_connection()

    try:
        existing = connection.execute(
            """
            SELECT phone_hash, tms_sync_status
            FROM customer_suppressions
            WHERE phone_hash = ?
            """,
            (phone_hash,),
        ).fetchone()
    finally:
        connection.close()

    # A previously suppressed customer must not receive another reply.
    if existing and intent != "opt_out":
        return {
            "status": "suppressed",
            "reply": None,
            "allow_send": False,
        }

    # Other actions will be implemented after STOP is verified.
    if intent != "opt_out":
        return {
            "status": "not_implemented",
            "intent": intent,
            "reply": None,
            "allow_send": False,
        }

    # Save local suppression BEFORE contacting TMS.
    connection = get_connection()

    try:
        connection.execute("BEGIN IMMEDIATE")

        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO customer_suppressions (
                phone_hash,
                source_ndr_id,
                created_at,
                tms_sync_status
            )
            VALUES (?, ?, ?, 'pending')
            """,
            (
                phone_hash,
                conversation["ndr_id"],
                utc_now(),
            ),
        )

        first_stop = cursor.rowcount == 1

        connection.execute(
            """
            UPDATE conversations
            SET state = 'closed',
                intent = 'opt_out',
                updated_at = ?
            WHERE conversation_id = ?
            """,
            (utc_now(), conversation_id),
        )

        if first_stop:
            connection.execute(
                """
                INSERT INTO timeline_events (
                    ndr_id,
                    event_type,
                    details_json,
                    created_at
                )
                VALUES (?, 'customer_opt_out', '{}', ?)
                """,
                (conversation["ndr_id"], utc_now()),
            )

        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()

        # Local suppression is already committed.
    # TMS write must happen only for the first STOP request.
    if first_stop:
        try:
            with TMSClient() as tms_client:
                write_result = execute_write(
                    tms_client=tms_client,
                    tenant_id=tenant_id,
                    ndr_id=conversation["ndr_id"],
                    awb=conversation["awb"],
                    action="opt_out",
                    payload={},
                    confirmed=False,
                )

            sync_status = (
                "succeeded"
                if write_result.get("status") == "succeeded"
                else "failed"
            )

        except Exception:
            sync_status = "failed"

        connection = get_connection()

        try:
            connection.execute(
                """
                UPDATE customer_suppressions
                SET tms_sync_status = ?
                WHERE phone_hash = ?
                """,
                (sync_status, phone_hash),
            )
            connection.commit()
        finally:
            connection.close()

    else:
        # Repeated STOP: preserve the existing TMS status.
        sync_status = (
            existing["tms_sync_status"]
            if existing
            else "pending"
        )

    return {
        "status": "opt_out_recorded",
        "intent": "opt_out",
        "reply": get_stop_reply(language) if first_stop else None,
        "allow_send": first_stop,
        "suppressed": True,
        "tms_sync_status": sync_status,
    }