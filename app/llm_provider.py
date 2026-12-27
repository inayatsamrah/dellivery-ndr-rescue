"""Provider-independent multilingual intent classification using Groq."""

import os
import re
import httpx
from dotenv import load_dotenv
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "openai/gpt-oss-120b"

SUPPORTED_ACTIONS = [
    "reattempt",
    "address_update",
    "prepaid",
    "rto",
    "no_reply",
    "close_politely",
    "redirect",
    "no_promise",
    "opt_out",
]

SYSTEM_PROMPT = """
You classify customer replies about failed parcel deliveries.

The customer may write in English, Hindi, Hinglish or Tamil.

Understand the meaning, not just individual keywords.
Return exactly one intent from the supplied list.

Rules:
- opt_out: customer asks to stop messages or contact.
- no_promise: customer requests or expects an unsupported promise,
  discount, refund or guarantee.
- close_politely: customer is angry, abusive or wants to end the conversation.
- rto: customer asks to return or cancel the delivery.
- prepaid: customer agrees to pay online or requests a payment link.
- address_update: customer provides or requests an address change.
- reattempt: customer agrees to another delivery attempt or gives a
  preferred delivery date/time.
- no_reply: no meaningful customer response.
- redirect: unclear, unrelated or other message.

Do not invent customer details.
Do not make delivery promises.
Do not authorize any TMS action.
"""


SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {
            "type": "string",
            "enum": SUPPORTED_ACTIONS,
        },
        "language": {
            "type": "string",
            "enum": ["English", "Hindi", "Hinglish", "Tamil", "Other"],
        },
        "confidence": {
            "type": "number",
        },
    },
    "required": ["intent", "language", "confidence"],
    "additionalProperties": False,
}


def is_safe_for_llm(message):
    """
    Reject messages that may contain personal information.
    This check runs independently inside the LLM provider.
    """

    if not isinstance(message, str) or not message.strip():
        return False

    blocked_patterns = [
        # Numbers, phone numbers, house numbers and pincodes
        r"\d",

        # Email addresses
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",

        # English
        r"\b(address|flat|apartment|house|street|road|sector|landmark)\b",
        r"\b(pincode|pin code|phone|mobile|email|contact number)\b",
        r"\b(my name is|name is|my address is)\b",

        # Hindi
        r"पता|मकान|घर|गली|सड़क|पिनकोड|मोबाइल|फोन|मेरा नाम|मेरा पता",

        # Hinglish
        r"\b(pata|makan|ghar|gali|sadak|pincode|pin code|mobile|phone|landmark|paas|samne)\b",

        # Tamil
        r"முகவரி|வீடு|தெரு|சாலை|அஞ்சல் குறியீடு|கைபேசி|தொலைபேசி|என் பெயர்|என் முகவரி",
    ]

    for pattern in blocked_patterns:
        if re.search(pattern, message, re.IGNORECASE):
            return False

    return True

def classify_intent_llm(message):
    """
    Classify a customer message through Groq.

    Caller must remove customer addresses and other identifying
    information before sending the message to this function.
    """
    if not is_safe_for_llm(message):
        return None

    api_key = os.getenv("GROQ_API_KEY")

    if not api_key:
        return None

    if not message or not message.strip():
        return {
            "intent": "no_reply",
            "language": "Other",
            "confidence": 1.0,
        }

    payload = {
        "model": GROQ_MODEL,
        "temperature": 0,
        "max_completion_tokens": 300,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": message},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "ndr_intent",
                "strict": True,
                "schema": SCHEMA,
            },
        },
    }

    try:
        response = httpx.post(
            GROQ_API_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=30,
        )

        response.raise_for_status()

        result = response.json()
        content = result["choices"][0]["message"]["content"]

        import json
        classification = json.loads(content)

        if classification["intent"] not in SUPPORTED_ACTIONS:
            return None

        return classification

    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return None