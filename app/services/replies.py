STOP_REPLIES = {
    "en": "You have been unsubscribed. We will not send you further delivery messages.",
    "hi": "आपको संदेशों की सूची से हटा दिया गया है। अब हम आपको डिलीवरी संदेश नहीं भेजेंगे।",
    "hinglish": "Aapko unsubscribe kar diya gaya hai. Ab hum aapko delivery messages nahi bhejenge.",
    "ta": "நீங்கள் விலகல் பட்டியலில் சேர்க்கப்பட்டுள்ளீர்கள். இனி உங்களுக்கு டெலிவரி செய்திகள் அனுப்பப்படாது.",
}


def get_stop_reply(language):
    """Return the fixed STOP acknowledgement in the customer's language."""
    language = (language or "en").strip().lower()
    return STOP_REPLIES.get(language, STOP_REPLIES["en"])
