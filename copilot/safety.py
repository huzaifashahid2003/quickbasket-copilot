import re


_PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+?92[\s-]?|0)3\d{2}[\s-]?\d{7}(?!\d)")
_CNIC_PATTERN = re.compile(r"(?<!\d)\d{5}-\d{7}-\d(?!\d)")
_EMAIL_PATTERN = re.compile(
    r"\b[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\b"
)
_CARD_PATTERN = re.compile(r"(?<!\d)(?:\d[ -]?){15}\d(?!\d)")


def mask_pii(text: str) -> str:
    masked_text = _CARD_PATTERN.sub("[CARD]", text)
    masked_text = _CNIC_PATTERN.sub("[CNIC]", masked_text)
    masked_text = _EMAIL_PATTERN.sub("[EMAIL]", masked_text)
    return _PHONE_PATTERN.sub("[PHONE]", masked_text)
