from app.conversation_engine import detect_intent

tests = [
    ("Please deliver tomorrow", "reattempt"),
    ("कल आ जाइए", "reattempt"),
    ("kal aa jana", "reattempt"),
    ("நாளை வாருங்கள்", "reattempt"),
    ("Stop messaging me", "opt_out"),
    ("संदेश मत भेजो", "opt_out"),
    ("செய்தி அனுப்பாதீர்கள்", "opt_out"),
]

failed = 0

for message, expected in tests:
    actual = detect_intent(message)
    result = "PASS" if actual == expected else "FAIL"

    print(
        f"{result} | {message} | "
        f"Expected: {expected} | Actual: {actual}"
    )

    if actual != expected:
        failed += 1

print(f"\nPassed: {len(tests) - failed}/{len(tests)}")
print(f"Failed: {failed}/{len(tests)}")

if failed:
    raise SystemExit(1)

print("\nALL MULTILINGUAL INTENT TESTS PASSED")