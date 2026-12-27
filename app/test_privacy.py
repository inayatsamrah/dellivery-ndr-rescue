
from unittest.mock import patch, Mock

from app.llm_provider import classify_intent_llm, is_safe_for_llm


def test_unsafe_messages_are_blocked():
    unsafe_messages = [
        "My address is 12 MG Road",
        "My phone number is 9876543210",
        "My pincode is 400001",
        "Mera pata Mumbai hai",
        "Mera ghar station ke paas hai",
        "என் முகவரி சென்னை",
        "என் கைபேசி எண் 9876543210",
        "Contact me at test@example.com",
    ]

    for message in unsafe_messages:
        assert is_safe_for_llm(message) is False

    print("UNSAFE MESSAGE TEST: PASSED")


def test_safe_messages_are_allowed():
    safe_messages = [
        "Please deliver tomorrow",
        "Kal delivery kar dena",
        "நாளை டெலிவரி செய்யுங்கள்",
    ]

    for message in safe_messages:
        assert is_safe_for_llm(message) is True

    print("SAFE MESSAGE TEST: PASSED")


def test_unsafe_message_never_reaches_groq():
    with patch("app.llm_provider.httpx.post") as mocked_post:
        result = classify_intent_llm("My phone number is 9876543210")

        assert result is None
        mocked_post.assert_not_called()

    print("GROQ PRIVACY BOUNDARY TEST: PASSED")


if __name__ == "__main__":
    test_unsafe_messages_are_blocked()
    test_safe_messages_are_allowed()
    test_unsafe_message_never_reaches_groq()
    print("\nALL PRIVACY TESTS PASSED")
