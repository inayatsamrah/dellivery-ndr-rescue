
import re

HINGLISH_WORDS = {
    "hai", "nahi", "kal", "parso", "bhej",
    "karo", "karta", "abhi", "mera", "mujhe", "toh"
}


def detect_language(text):
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta"

    if re.search(r"[\u0900-\u097F]", text):
        return "hi"

    words = set(re.findall(r"[a-z]+", text.lower()))

    if HINGLISH_WORDS & words:
        return "hinglish"

    return "en"


samples = [
    "Please deliver tomorrow",
    "UPI link bhej do",
    "कल शाम को भेजिए",
    "நாளை மாலை வாருங்கள்"
]

for sample in samples:
    print(detect_language(sample), repr(sample))