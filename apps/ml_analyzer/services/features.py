import math
import re
from urllib.parse import urlparse

MESSENGER_RE = re.compile(
    r"(?:(?<![\w.+-])@[a-zA-Z0-9_]{4,}(?![\w.-])|t\.me/|wa\.me/|telegram|телеграм|whatsapp|вотсап|viber|вайбер)",
    re.I,
)
PHONE_RE = re.compile(r"(?<!\w)\+?\d[\d\s()\-]{7,}\d(?!\w)")
URGENCY_RE = re.compile(
    r"срочно|только сегодня|до конца дня|последний шанс|торопитесь|поторопитесь|цена только сегодня",
    re.I,
)
ADVANCE_PAYMENT_RE = re.compile(
    r"предоплат|задаток|перевод на карту|оплата до отправки|оплатить заранее|бронь по предоплате",
    re.I,
)


def listing_text(listing):
    return "\n".join(filter(None, [listing.title, listing.description or "", listing.seller_name or ""]))


def extract_markers(listing):
    text = listing_text(listing)
    url_host = urlparse(listing.url).hostname or ""
    has_urgency = bool(URGENCY_RE.search(text))
    has_advance_payment = bool(ADVANCE_PAYMENT_RE.search(text))
    return {
        "external_messenger_mentioned": bool(MESSENGER_RE.search(text)),
        "phone_number_present": bool(PHONE_RE.search(text)),
        "urgency_language": has_urgency,
        "advance_payment_requested": has_advance_payment,
        "urgency_or_advance_payment": has_urgency or has_advance_payment,
        "description_missing": not bool((listing.description or "").strip()),
        "price_missing": listing.price is None,
        "seller_id_missing": not bool(listing.seller_id),
        "seller_name_generic": (listing.seller_name or "").strip().lower() in {"", "не указан", "частное лицо"},
        "title_very_short": len((listing.title or "").strip()) < 8,
        "description_very_short": 0 < len((listing.description or "").strip()) < 25,
        "source_host": url_host,
    }


def numeric_features(listing):
    title = listing.title or ""
    description = listing.description or ""
    text = listing_text(listing)
    price = float(listing.price) if listing.price is not None else 0.0
    digits = sum(ch.isdigit() for ch in text)
    return [
        math.log1p(max(price, 0)),
        len(title), len(description), len(text),
        digits / max(len(text), 1),
        text.count("!") / max(len(text), 1),
        len(re.findall(r"https?://|www\.", text, re.I)),
        int(listing.price is None),
        int(not description.strip()),
        int(not listing.seller_id),
    ]
