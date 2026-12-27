
import os
import json
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

API_KEY = os.getenv("GROQ_API_KEY")
API_URL = "https://api.groq.com/openai/v1/chat/completions"

MODELS = [
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
]

SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {
            "type": "string",
            "enum": [
                "reattempt", "address_update", "prepaid", "rto",
                "close_politely", "redirect", "no_promise", "opt_out"
            ]
        }
    },
    "required": ["intent"],
    "additionalProperties": False
}

TESTS = [
    ("English", "Please deliver tomorrow evening.", "reattempt"),
    ("Hindi", "हाँ चाहिए, परसों शाम में आ जाइए।", "reattempt"),
    ("Hinglish", "UPI link bhej do, abhi pay karta hoon", "prepaid"),
    ("Tamil", "தள்ளுபடி கொடுத்தால் வாங்குகிறேன்.", "no_promise"),
]


def classify(client, model, message):
    response = client.post(
        API_URL,
        headers={"Authorization": f"Bearer {API_KEY}"},
        json={
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You classify customer messages about failed parcel "
                        "deliveries. Understand English, Hindi, Hinglish and "
                        "Tamil. Return only the intent from the supplied JSON "
                        "schema. A request for a delivery attempt is reattempt. "
                        "A request for online payment is prepaid. A request "
                        "for a discount as a condition is no_promise. "
                        "Do not use no_reply; this function only receives "
                        "messages that exist."
                    )
                },
                {"role": "user", "content": message}
            ],
            "temperature": 0,
            "max_completion_tokens": 300,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "ndr_intent",
                    "strict": True,
                    "schema": SCHEMA
                }
            }
        },
        timeout=60
    )

    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    return json.loads(content)


def main():
    if not API_KEY:
        print("ERROR: GROQ_API_KEY missing from .env")
        return

    print("UTF-8 file:", __file__)
    print("Models:", MODELS)

    for language, message, expected in TESTS:
        print(f"\nINPUT {language}: {message!r}")

    with httpx.Client() as client:
        for model in MODELS:
            print(f"\n{'=' * 60}")
            print("MODEL:", model)
            print("=" * 60)

            for language, message, expected in TESTS:
                try:
                    result = classify(client, model, message)
                    actual = result["intent"]
                    status = "PASS" if actual == expected else "CHECK"

                    print(
                        f"{language}: {status} | "
                        f"Expected={expected} | Got={actual}"
                    )

                except httpx.HTTPStatusError as error:
                    print(
                        f"{language}: HTTP {error.response.status_code} | "
                        f"{error.response.text[:400]}"
                    )
                except Exception as error:
                    print(
                        f"{language}: ERROR | "
                        f"{type(error).__name__}: {str(error)[:300]}"
                    )


if __name__ == "__main__":
    main()
