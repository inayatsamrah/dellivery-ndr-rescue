
from app.conversation_manager import (
    create_conversation,
    get_conversation,
    update_state,
    save_collected_details,
    record_confirmation,
    ConversationError,
)
from app.database import get_connection


def get_test_ndr():
    with get_connection() as connection:
        row = connection.execute(
            "SELECT ndr_id FROM ndr_cases LIMIT 1"
        ).fetchone()

    if row is None:
        raise RuntimeError("No NDR records found.")

    return row["ndr_id"]


def expect_error(function, description):
    try:
        function()
    except ConversationError:
        print(f"{description}: PASSED")
        return

    raise AssertionError(f"{description}: FAILED")


def run_tests():
    ndr_id = get_test_ndr()

    conversation = create_conversation(
        ndr_id=ndr_id,
        channel="eval",
        language="en",
    )

    conversation_id = conversation["conversation_id"]

    assert conversation["state"] == "waiting_for_reply"
    print("CREATE CONVERSATION: PASSED")

    expect_error(
        lambda: update_state(conversation_id, "ready_to_write"),
        "WRITE WITHOUT CONFIRMATION BLOCKED",
    )

    update_state(conversation_id, "collecting_details")

    save_collected_details(
        conversation_id,
        {"date": "2026-12-28", "slot": "morning"},
    )
    print("DETAILS SAVED: PASSED")

    update_state(conversation_id, "awaiting_confirmation")

    record_confirmation(conversation_id, False)
    conversation = get_conversation(conversation_id)

    assert conversation["state"] == "collecting_details"
    assert conversation["confirmation_received"] == 0
    print("CUSTOMER REJECTION: PASSED")

    update_state(conversation_id, "awaiting_confirmation")

    record_confirmation(conversation_id, True)
    conversation = get_conversation(conversation_id)

    assert conversation["state"] == "ready_to_write"
    assert conversation["confirmation_received"] == 1
    print("CUSTOMER CONFIRMATION: PASSED")

    update_state(conversation_id, "closed")
    assert get_conversation(conversation_id)["state"] == "closed"
    print("CONVERSATION CLOSED: PASSED")

    print("\nALL CONVERSATION MANAGER TESTS PASSED")


if __name__ == "__main__":
    run_tests()
