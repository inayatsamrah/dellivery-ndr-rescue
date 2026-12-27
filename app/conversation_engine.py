
import re
import json
import os
import unicodedata
from pathlib import Path
from datetime import datetime, timezone
from app.llm_provider import classify_intent_llm


# --------------------------------------------------
# PROJECT CONFIGURATION
# --------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent

SAMPLE_FILE = Path(os.getenv("SAMPLE_CONVERSATIONS_FILE", str(ROOT / "sample_conversations.jsonl")))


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
    """Normalize customer text without damaging Unicode characters."""

    if not isinstance(message, str):
        return ""

    message = unicodedata.normalize("NFC", message)
    message = message.casefold()

    return re.sub(r"\s+", " ", message.strip())


def contains_pattern(text, patterns):
    """Check whether any normalized pattern matches."""

    text = normalize_message(text)

    for pattern in patterns:
        pattern = unicodedata.normalize("NFC", pattern).casefold()

        if re.search(pattern, text, re.IGNORECASE):
            return True

    return False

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


def safe_message_for_llm(message):
    """
    Conservative privacy gate before external LLM processing.
    Returns None whenever a message may contain personal information.
    """

    if not isinstance(message, str) or not message.strip():
        return None

    text = message.strip()

    sensitive_patterns = [
        # English address and identity indicators
        r"\b(address|flat|apartment|house|street|road|sector|landmark)\b",
        r"\b(pincode|pin code|phone|mobile|email|contact number)\b",
        r"\b(my name is|name is|my address is)\b",

        # Hindi address and identity indicators
        r"पता|मकान|घर का नंबर|गली|सड़क|पिनकोड|मोबाइल|फोन",
        r"मेरा नाम|मेरा पता",

        # Tamil address and identity indicators
        r"முகவரி|வீடு|தெரு|சாலை|அஞ்சல் குறியீடு|கைபேசி|தொலைபேசி",
        r"என் பெயர்|என் முகவரி",

        # Email addresses
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",

        # Indian mobile numbers with optional country code
        r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)",

        # International-style phone numbers
        r"(?<!\d)\+?\d[\d\s().-]{7,}\d(?!\d)",

        # Any numeric characters, including pincodes and house numbers
        r"\d",
    ]

    for pattern in sensitive_patterns:
        if re.search(pattern, text, re.IGNORECASE):
            return None

    return normalize_message(text)



def classify_with_fallback(message):
    """
    Use local rules first, then Groq if the local result is unclear.
    """

    local_intent = detect_intent(message)

    # Local rules have priority.
    if local_intent and local_intent != "redirect":
        return local_intent

    safe_message = safe_message_for_llm(message)

    if not safe_message:
        return local_intent or "redirect"

    result = classify_intent_llm(safe_message)

    if not result:
        return local_intent or "redirect"

    intent = result.get("intent")
    confidence = result.get("confidence", 0)

    if intent not in SUPPORTED_ACTIONS:
        return local_intent or "redirect"

    if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        return local_intent or "redirect"

    if confidence < 0.70:
        return local_intent or "redirect"

    return intent

def classify_conversation(conversation, use_llm=True):
    """
    Classify a complete customer conversation.

    STOP always takes priority across all customer turns.
    Local rules are preferred; Groq handles unclear messages.
    """

    customer_turns = conversation.get("customer_turns", [])

    if not customer_turns:
        return "no_reply"

    # STOP check across every customer turn.
    for message in customer_turns:
        if detect_intent(message) == "opt_out":
            return "opt_out"

    # First meaningful customer message determines the intent.
    for message in customer_turns:
        if detect_intent(message):
            if use_llm:
                return classify_with_fallback(message)

            return detect_intent(message)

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

        predicted = classify_conversation(conversation, use_llm=False)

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
