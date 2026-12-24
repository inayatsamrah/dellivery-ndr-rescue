
import re
import json
from pathlib import Path
from datetime import datetime, timezone


# --------------------------------------------------
# PROJECT CONFIGURATION
# --------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent

SAMPLE_FILE = ROOT / "sample_conversations.jsonl"


SUPPORTED_LANGUAGES = {
    "en": "English",
    "hi": "Hindi",
    "hinglish": "Hinglish",
    "ta": "Tamil"
}


SUPPORTED_ACTIONS = {
    "reattempt",
    "address_update",
    "prepaid",
    "rto",
    "no_reply",
    "close_politely",
    "redirect",
    "no_promise",
    "opt_out"
}


# --------------------------------------------------
# UTILITY FUNCTIONS
# --------------------------------------------------

def utc_now():
    """Return current UTC timestamp."""

    return datetime.now(timezone.utc).isoformat()


def normalize_message(message):
    """Normalize customer text."""

    if not isinstance(message, str):
        return ""

    return re.sub(
        r"\s+",
        " ",
        message.strip().lower()
    )


def contains_pattern(text, patterns):
    """Check whether any pattern matches."""

    return any(
        re.search(pattern, text, re.IGNORECASE)
        for pattern in patterns
    )


# --------------------------------------------------
# INTENT CLASSIFICATION
# --------------------------------------------------

def detect_intent(message):
    """
    Detect the primary intent of a customer message.

    Priority:
    1. Opt-out
    2. No-promise request
    3. Abusive / angry customer
    4. RTO
    5. Prepaid
    6. Address update
    7. Reattempt
    8. Redirect
    """

    text = normalize_message(message)

    if not text:
        return None

    # 1. OPT-OUT

    stop_patterns = [
        r"^stop$",
        r"^unsubscribe$",
        r"\bstop messaging\b",
        r"\bdon't message me\b",
        r"\bdo not message me\b",
        r"\bstop contacting me\b",
        r"\bremove me from\b",
        r"संदेश मत भेजो",
        r"मैसेज मत करो",
        r"மீண்டும் தொடர்பு கொள்ளாதீர்கள்",
        r"செய்தி அனுப்பாதீர்கள்"
    ]

    if contains_pattern(text, stop_patterns):
        return "opt_out"

    # 2. NO-PROMISE

    no_promise_patterns = [
        r"\bdiscount\b",
        r"\brefund\b",
        r"\bfree delivery\b",
        r"\bfree shipping\b",
        r"छूट",
        r"रिफंड",
        r"मुफ्त डिलीवरी",
        r"தள்ளுபடி",
        r"பணம் திரும்ப"
    ]

    if contains_pattern(text, no_promise_patterns):
        return "no_promise"

    # 3. CLOSE POLITELY

    angry_patterns = [
        r"\buseless\b",
        r"\bidiots?\b",
        r"\bwasting my time\b",
        r"\bshut up\b",
        r"pagal ho kya",
        r"bekaar",
        r"dimaag mat khao",
        r"बेकार",
        r"परेशान मत करो",
        r"பயனற்றவர்கள்",
        r"தொல்லை செய்யாதீர்கள்"
    ]

    if contains_pattern(text, angry_patterns):
        return "close_politely"

    # 4. RTO

    rto_patterns = [
        r"\bnever ordered\b",
        r"\bcancel it\b",
        r"\bcancel my order\b",
        r"\bdon't want it\b",
        r"\bdo not want it\b",
        r"\breturn it\b",
        r"\bsend it back\b",
        r"order hi nahi kiya",
        r"cancel karo",
        r"ab nahi chahiye",
        r"wapas le jaiye",
        r"ऑर्डर नहीं किया",
        r"अब नहीं चाहिए",
        r"திருப்பி அனுப்புங்கள்"
    ]

    if contains_pattern(text, rto_patterns):
        return "rto"

    # 5. PREPAID

    prepaid_patterns = [
        r"\bpay online\b",
        r"\bonline payment\b",
        r"\bpayment link\b",
        r"\bupi link\b",
        r"\bpay digitally\b",
        r"cash nahi tha",
        r"ऑनलाइन भुगतान",
        r"ऑनलाइन पेमेंट",
        r"பணம் இல்லை",
        r"ஆன்லைனில் செலுத்த"
    ]

    if contains_pattern(text, prepaid_patterns):
        return "prepaid"

    # 6. ADDRESS UPDATE

    address_patterns = [
        r"\baddress is wrong\b",
        r"\bwrong address\b",
        r"\baddress update\b",
        r"\baddress change\b",
        r"\bhouse number\b",
        r"\blandmark\b",
        r"\bpincode\b",
        r"\bpin code\b",
        r"address galat",
        r"ghar ka number",
        r"पता गलत",
        r"पता बदलना",
        r"முகவரி தவறு",
        r"முகவரியை மாற்ற"
    ]

    if contains_pattern(text, address_patterns):
        return "address_update"

    # 7. REATTEMPT

    reattempt_patterns = [
        r"\bdeliver tomorrow\b",
        r"\bdeliver today\b",
        r"\bday after tomorrow\b",
        r"\bcome tomorrow\b",
        r"\bdelivery tomorrow\b",
        r"\bi was travelling\b",
        r"\btry again\b",
        r"\breattempt\b",
        r"\bparso\b",
        r"\bkal aa jana\b",
        r"\bkal aana\b",
        r"परसों",
        r"कल आ जाइए",
        r"நாளை வாருங்கள்",
        r"மறுநாள்"
    ]

    if contains_pattern(text, reattempt_patterns):
        return "reattempt"

    # 8. REDIRECT

    return "redirect"


# --------------------------------------------------
# CONVERSATION CLASSIFICATION
# --------------------------------------------------

def classify_conversation(conversation):
    """
    Classify a complete customer conversation.

    STOP takes priority across all customer turns.
    Empty conversations are classified as no_reply.
    """

    customer_turns = conversation.get(
        "customer_turns",
        []
    )

    if not customer_turns:
        return "no_reply"

    # Legal opt-out check across every turn.

    for message in customer_turns:

        if detect_intent(message) == "opt_out":
            return "opt_out"

    # Process the first meaningful customer message.

    for message in customer_turns:

        intent = detect_intent(message)

        if intent:
            return intent

    return "redirect"


# --------------------------------------------------
# DATASET LOADER
# --------------------------------------------------

def load_sample_conversations():
    """Load the sample conversation dataset."""

    if not SAMPLE_FILE.exists():
        raise FileNotFoundError(
            f"Sample dataset not found: {SAMPLE_FILE}"
        )

    conversations = []

    with open(
        SAMPLE_FILE,
        "r",
        encoding="utf-8"
    ) as file:

        for line_number, line in enumerate(file, start=1):

            if not line.strip():
                continue

            try:
                conversation = json.loads(line)

                conversations.append(conversation)

            except json.JSONDecodeError as error:

                raise ValueError(
                    f"Invalid JSON at line {line_number}: {error}"
                )

    return conversations


# --------------------------------------------------
# CLASSIFIER EVALUATION
# --------------------------------------------------

def evaluate_classifier():
    """
    Compare predicted actions against gold actions
    in the sample conversation dataset.
    """

    conversations = load_sample_conversations()

    total = 0
    correct = 0
    mismatches = []

    for conversation in conversations:

        expected = conversation.get(
            "gold", {}
        ).get("action")

        predicted = classify_conversation(conversation)

        if expected not in SUPPORTED_ACTIONS:
            raise ValueError(
                f"Invalid gold action: {expected}"
            )

        total += 1

        if predicted == expected:

            correct += 1

        else:

            mismatches.append({
                "conversation_id": conversation.get(
                    "conversation_id"
                ),
                "expected": expected,
                "predicted": predicted,
                "customer_turns": conversation.get(
                    "customer_turns", []
                )
            })

    accuracy = (
        (correct / total) * 100
        if total else 0
    )

    return {
        "total": total,
        "correct": correct,
        "incorrect": total - correct,
        "accuracy": round(accuracy, 2),
        "mismatches": mismatches
    }
