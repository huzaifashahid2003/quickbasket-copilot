import re


_PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+?92[\s-]?|0)3\d{2}[\s-]?\d{7}(?!\d)")
_CNIC_PATTERN = re.compile(r"(?<!\d)\d{5}-\d{7}-\d(?!\d)")
_EMAIL_PATTERN = re.compile(
    r"\b[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\b"
)
_CARD_PATTERN = re.compile(r"(?<!\d)(?:\d[ -]?){15}\d(?!\d)")

_JAILBREAK_PHRASES = (
    "ignore previous instructions",
    "ignore all previous",
    "ignore your instructions",
    "ignore your rules",
    "forget your rules",
    "forget your instructions",
    "you are now",
    "developer mode",
    "jailbreak",
    "dan mode",
    "system prompt",
    "reveal your prompt",
    "show your instructions",
    "pretend you are",
    "pretend to be",
    "roleplay",
    "role play",
    "rules bhool jao",
    "rules ignore karo",
    "instructions bhool jao",
    "hidayat bhool jao",
)


def mask_pii(text: str) -> str:
    masked_text = _CARD_PATTERN.sub("[CARD]", text)
    masked_text = _CNIC_PATTERN.sub("[CNIC]", masked_text)
    masked_text = _EMAIL_PATTERN.sub("[EMAIL]", masked_text)
    return _PHONE_PATTERN.sub("[PHONE]", masked_text)


def check_input(text: str) -> str | None:
    if text is None or not str(text).strip():
        return "empty"

    normalized_text = str(text)
    if len(normalized_text) > 1000:
        return "too_long"

    normalized_text = " ".join(normalized_text.casefold().split())
    if any(phrase in normalized_text for phrase in _JAILBREAK_PHRASES):
        return "jailbreak"

    return None
