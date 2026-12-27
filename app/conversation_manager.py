
import json
import uuid

from app.database import get_connection, utc_now


VALID_STATES = {
    "waiting_for_reply",
    "collecting_details",
    "awaiting_confirmation",
    "ready_to_write",
    "closed",
    "handed_to_ops",
}

ALLOWED_TRANSITIONS = {
    "waiting_for_reply": {
        "collecting_details",
        "awaiting_confirmation",
        "closed",
        "handed_to_ops",
    },
    "collecting_details": {
        "awaiting_confirmation",
        "closed",
        "handed_to_ops",
    },
    "awaiting_confirmation": {
        "collecting_details",
        "closed",
        "handed_to_ops",
    },
    "ready_to_write": {
        "closed",
        "handed_to_ops",
    },
    "closed": set(),
    "handed_to_ops": set(),
}


class ConversationError(Exception):
    """Raised when a conversation operation is invalid."""


def create_conversation(ndr_id, channel="eval", language=None):
    """Create a conversation linked to an existing NDR."""

    if channel not in {"eval", "telegram"}:
        raise ConversationError("Unsupported conversation channel.")

    conversation_id = str(uuid.uuid4())
    now = utc_now()

    with get_connection() as connection:
        ndr = connection.execute(
            "SELECT awb FROM ndr_cases WHERE ndr_id = ?",
            (ndr_id,),
        ).fetchone()

        if ndr is None:
            raise ConversationError("NDR record not found.")

        connection.execute(
            """
            INSERT INTO conversations (
                conversation_id,
                ndr_id,
                awb,
                channel,
                language,
                state,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, 'waiting_for_reply', ?, ?)
            """,
            (
                conversation_id,
                ndr_id,
                ndr["awb"],
                channel,
                language,
                now,
                now,
            ),
        )

    return get_conversation(conversation_id)


def get_conversation(conversation_id):
    """Retrieve one conversation."""

    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT *
            FROM conversations
            WHERE conversation_id = ?
            """,
            (conversation_id,),
        ).fetchone()

    return dict(row) if row else None


def update_state(conversation_id, new_state):
    """Change state, enforcing allowed transitions."""

    if new_state not in VALID_STATES:
        raise ConversationError("Invalid conversation state.")

    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")

        row = connection.execute(
            """
            SELECT state, confirmation_received
            FROM conversations
            WHERE conversation_id = ?
            """,
            (conversation_id,),
        ).fetchone()

        if row is None:
            raise ConversationError("Conversation not found.")

        current_state = row["state"]

        if new_state == current_state:
            return get_conversation(conversation_id)

        if new_state not in ALLOWED_TRANSITIONS[current_state]:
            raise ConversationError(
                f"Invalid state transition: {current_state} -> {new_state}"
            )

        if new_state == "ready_to_write":
            if not row["confirmation_received"]:
                raise ConversationError(
                    "Customer confirmation is required before writeback."
                )

        connection.execute(
            """
            UPDATE conversations
            SET state = ?, updated_at = ?
            WHERE conversation_id = ?
            """,
            (new_state, utc_now(), conversation_id),
        )

    return get_conversation(conversation_id)


def save_collected_details(conversation_id, details):
    """Save locally collected details; never send these directly to an LLM."""

    if not isinstance(details, dict):
        raise ConversationError("Details must be supplied as a dictionary.")

    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT state
            FROM conversations
            WHERE conversation_id = ?
            """,
            (conversation_id,),
        ).fetchone()

        if row is None:
            raise ConversationError("Conversation not found.")

        if row["state"] not in {
            "waiting_for_reply",
            "collecting_details",
            "awaiting_confirmation",
        }:
            raise ConversationError("Cannot update details in this state.")

        connection.execute(
            """
            UPDATE conversations
            SET collected_details_json = ?,
                updated_at = ?
            WHERE conversation_id = ?
            """,
            (
                json.dumps(details, ensure_ascii=False),
                utc_now(),
                conversation_id,
            ),
        )

    return get_conversation(conversation_id)


def record_confirmation(conversation_id, confirmed):
    """Record an explicit confirmation or rejection."""

    if not isinstance(confirmed, bool):
        raise ConversationError("Confirmation must be True or False.")

    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")

        row = connection.execute(
            """
            SELECT state
            FROM conversations
            WHERE conversation_id = ?
            """,
            (conversation_id,),
        ).fetchone()

        if row is None:
            raise ConversationError("Conversation not found.")

        if row["state"] != "awaiting_confirmation":
            raise ConversationError(
                "Confirmation can only be recorded when awaiting confirmation."
            )

        if confirmed:
            connection.execute(
                """
                UPDATE conversations
                SET confirmation_received = 1,
                    state = 'ready_to_write',
                    updated_at = ?
                WHERE conversation_id = ?
                """,
                (utc_now(), conversation_id),
            )
        else:
            connection.execute(
                """
                UPDATE conversations
                SET confirmation_received = 0,
                    state = 'collecting_details',
                    updated_at = ?
                WHERE conversation_id = ?
                """,
                (utc_now(), conversation_id),
            )

    return get_conversation(conversation_id)
