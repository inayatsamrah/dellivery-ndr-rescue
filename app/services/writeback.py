
import hashlib
import json
import sqlite3

from app.database import get_connection, utc_now
from app.services.safety_rules import (
    SafetyRuleError,
    validate_action,
)


class WritebackError(Exception):
    """Raised when a TMS write cannot safely be completed."""


SUPPORTED_ACTIONS = {
    "reattempt",
    "address",
    "prepaid",
    "rto",
    "opt_out",
}


def _canonical_json(data):
    """Return deterministic JSON for hashing and storage."""
    return json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def create_idempotency_key(tenant_id, ndr_id, action, payload):
    """Create a stable key for one specific intended action."""
    source = "|".join([
        str(tenant_id),
        str(ndr_id),
        str(action),
        _canonical_json(payload),
    ])

    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    return f"ndr-{digest}"


def _add_timeline_event(connection, ndr_id, event_type, details):
    """Store sanitized event details. Never store customer PII here."""
    connection.execute(
        """
        INSERT INTO timeline_events
            (ndr_id, event_type, details_json, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (
            ndr_id,
            event_type,
            _canonical_json(details),
            utc_now(),
        ),
    )


def _validate_payload(action, payload):
    if not isinstance(payload, dict):
        raise WritebackError("Payload must be a dictionary.")

    required_fields = {
        "reattempt": {"date", "slot", "note"},
        "address": {"line1", "landmark", "city", "pincode"},
        "prepaid": set(),
        "rto": {"reason"},
        "opt_out": set(),
    }

    missing = required_fields[action] - payload.keys()

    if missing:
        raise WritebackError(
            f"Missing required fields for {action}: "
            f"{', '.join(sorted(missing))}"
        )


def _call_tms(tms_client, awb, action, payload, idempotency_key):
    """Call the matching existing TMS client method."""
    if action == "reattempt":
        return tms_client.create_reattempt(
            awb=awb,
            date=payload["date"],
            slot=payload["slot"],
            note=payload["note"],
            idempotency_key=idempotency_key,
        )

    if action == "address":
        return tms_client.update_address(
            awb=awb,
            line1=payload["line1"],
            landmark=payload["landmark"],
            city=payload["city"],
            pincode=payload["pincode"],
            idempotency_key=idempotency_key,
        )

    if action == "prepaid":
        return tms_client.convert_to_prepaid(
            awb=awb,
            idempotency_key=idempotency_key,
        )

    if action == "rto":
        return tms_client.mark_rto(
            awb=awb,
            reason=payload["reason"],
            idempotency_key=idempotency_key,
        )

    if action == "opt_out":
        return tms_client.opt_out(
            awb=awb,
            idempotency_key=idempotency_key,
        )

    raise WritebackError(f"Unsupported action: {action}")


def _safe_response(response):
    """Remove common customer-identifying fields before database storage."""
    if not isinstance(response, dict):
        return {"result": str(response)}

    sensitive_words = (
        "phone",
        "mobile",
        "address",
        "customer_name",
        "customer_phone",
        "token",
        "api_key",
    )

    safe = {}

    for key, value in response.items():
        if any(word in key.lower() for word in sensitive_words):
            continue

        if isinstance(value, dict):
            safe[key] = _safe_response(value)
        elif isinstance(value, list):
            safe[key] = [
                _safe_response(item) if isinstance(item, dict) else item
                for item in value
            ]
        else:
            safe[key] = value

    return safe


def execute_write(
    tms_client,
    tenant_id,
    ndr_id,
    awb,
    action,
    payload,
    confirmed=False,
):
    """
    Safely execute one TMS write.

    Safety rules are checked before reserving or sending a write.
    The intended write is committed to SQLite before TMS is contacted.
    An uncertain network outcome is marked UNKNOWN and is never blindly
    submitted again by this function.
    """

    if action not in SUPPORTED_ACTIONS:
        raise WritebackError(f"Unsupported action: {action}")

    if not tenant_id or not ndr_id or not awb:
        raise WritebackError("tenant_id, ndr_id and awb are required.")

    _validate_payload(action, payload)

    # Apply business safety rules before any database reservation or TMS call.
    try:
        validate_action(
            action=action,
            payload=payload,
            confirmed=confirmed,
            tms_client=tms_client,
        )
    except SafetyRuleError as exc:
        raise WritebackError(str(exc)) from exc

    # Confirm that the AWB belongs to the supplied NDR record.
    check_connection = get_connection()

    try:
        ndr_record = check_connection.execute(
            "SELECT awb FROM ndr_cases WHERE ndr_id = ?",
            (ndr_id,),
        ).fetchone()
    finally:
        check_connection.close()

    if not ndr_record:
        raise WritebackError("NDR record not found.")

    if str(ndr_record["awb"]) != str(awb):
        raise WritebackError("AWB does not match the supplied NDR record.")

    idempotency_key = create_idempotency_key(
        tenant_id,
        ndr_id,
        action,
        payload,
    )

    payload_json = _canonical_json(payload)
    connection = get_connection()

    try:
        # Reserve the write atomically before contacting TMS.
        connection.execute("BEGIN IMMEDIATE")

        existing = connection.execute(
            """
            SELECT id, status, response_json
            FROM write_actions
            WHERE idempotency_key = ?
            """,
            (idempotency_key,),
        ).fetchone()

        if existing:
            connection.commit()

            return {
                "status": existing["status"],
                "idempotency_key": idempotency_key,
                "response": (
                    json.loads(existing["response_json"])
                    if existing["response_json"]
                    else None
                ),
                "message": (
                    "This action was already recorded. "
                    "No new TMS request was sent."
                ),
            }

        now = utc_now()

        try:
            cursor = connection.execute(
                """
                INSERT INTO write_actions (
                    tenant_id,
                    ndr_id,
                    awb,
                    action,
                    payload_json,
                    idempotency_key,
                    status,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    tenant_id,
                    ndr_id,
                    awb,
                    action,
                    payload_json,
                    idempotency_key,
                    now,
                    now,
                ),
            )

        except sqlite3.IntegrityError as exc:
            connection.rollback()

            raise WritebackError(
                "Write blocked by a database constraint. "
                "Check whether another reattempt is already active or completed."
            ) from exc

        write_id = cursor.lastrowid

        _add_timeline_event(
            connection,
            ndr_id,
            "write_intended",
            {
                "action": action,
                "write_id": write_id,
                "status": "pending",
            },
        )

        connection.commit()

    finally:
        connection.close()

    # The pending intent is now safely committed.
    # Do not automatically retry this POST if its outcome is uncertain.
    try:
        response = _call_tms(
            tms_client,
            awb,
            action,
            payload,
            idempotency_key,
        )

        safe_response = _safe_response(response)

        connection = get_connection()

        try:
            connection.execute("BEGIN IMMEDIATE")

            connection.execute(
                """
                UPDATE write_actions
                SET status = 'succeeded',
                    response_json = ?,
                    error_message = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    _canonical_json(safe_response),
                    utc_now(),
                    write_id,
                ),
            )

            _add_timeline_event(
                connection,
                ndr_id,
                "write_succeeded",
                {
                    "action": action,
                    "write_id": write_id,
                    "status": "succeeded",
                },
            )

            connection.commit()

        finally:
            connection.close()

        return {
            "status": "succeeded",
            "idempotency_key": idempotency_key,
            "response": safe_response,
        }

    except Exception as exc:
        # A timeout or connection failure does not prove that TMS rejected
        # the request. Mark UNKNOWN rather than risking a duplicate write.
        connection = get_connection()

        try:
            connection.execute("BEGIN IMMEDIATE")

            connection.execute(
                """
                UPDATE write_actions
                SET status = 'unknown',
                    error_message = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    type(exc).__name__,
                    utc_now(),
                    write_id,
                ),
            )

            _add_timeline_event(
                connection,
                ndr_id,
                "write_outcome_unknown",
                {
                    "action": action,
                    "write_id": write_id,
                    "status": "unknown",
                    "error_type": type(exc).__name__,
                },
            )

            connection.commit()

        finally:
            connection.close()

        return {
            "status": "unknown",
            "idempotency_key": idempotency_key,
            "message": (
                "TMS outcome is uncertain. Reconcile with TMS before "
                "attempting this action again."
            ),
        }
