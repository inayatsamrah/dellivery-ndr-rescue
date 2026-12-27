import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from collections import Counter, defaultdict

from app.conversation_engine import (
    load_sample_conversations,
    detect_intent,
)

data = load_sample_conversations()

safe_candidates = []
excluded = Counter()
language_counts = defaultdict(Counter)

for conversation in data:
    language = conversation.get("language", "unknown")
    expected = conversation.get("gold", {}).get("action")
    turns = conversation.get("customer_turns", [])

    if not turns:
        excluded["no_reply"] += 1
        continue

    if (
        expected in ("address_update", "no_reply", "opt_out")
        or conversation.get("reason_code") == "ADDRESS_ISSUE"
    ):
        excluded["address_or_sensitive_intent"] += 1
        continue
    if any(detect_intent(message) == "opt_out" for message in turns):
        excluded["opt_out_safety"] += 1
        continue

    message = turns[0]

    # Conservative exclusion of messages containing digits
    # or common address/identity indicators.
    sensitive_terms = [
        "address", "flat", "house", "street", "road",
        "sector", "pincode", "pin code", "phone",
        "mobile", "email"
    ]

    lower_message = message.lower()

    if any(term in lower_message for term in sensitive_terms):
        excluded["sensitive_text"] += 1
        continue

    if any(char.isdigit() for char in message):
        excluded["contains_digits"] += 1
        continue

    safe_candidates.append(conversation)
    language_counts[language][expected] += 1

print("Total conversations:", len(data))
print("Safe candidates:", len(safe_candidates))
print("\nExcluded:")
for reason, count in excluded.items():
    print(f"{reason}: {count}")

print("\nSafe candidates by language and intent:")
for language, intents in language_counts.items():
    print(language, dict(intents))
