import hashlib
import re
import unicodedata
from datetime import date, datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlparse


def news_window():
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    # February 29 maps to February 28 in a non-leap year.
    earliest = today.replace(year=today.year - 2, day=28 if (today.month, today.day) == (2, 29) else today.day)
    return earliest, today


def publication_date(value):
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}(?:[T ]|$)", value):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def fresh_publication(value):
    published = publication_date(value)
    earliest, today = news_window()
    return published is not None and earliest <= published <= today


def normalize(value):
    value = unicodedata.normalize("NFKC", str(value or "")).casefold().replace("ё", "е")
    return re.sub(r"[^\w]+", " ", value, flags=re.UNICODE).strip()


def entity_id(kind, name):
    return hashlib.sha256(f"{kind}:{normalize(name)}".encode()).hexdigest()[:20]


def parse_month(value):
    if isinstance(value, datetime):
        return value.month
    text = normalize(value)
    if text.isdigit() and 1 <= int(text) <= 12:
        return int(text)
    stems = ("янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")
    for i, stem in enumerate(stems, 1):
        if text.startswith(stem) or (i == 5 and text.startswith("мая")):
            return i
    return None


def valid_inn(value):
    if not value.isdigit() or len(value) not in (10, 12):
        return False
    def digit(weights):
        return sum(int(value[i]) * w for i, w in enumerate(weights)) % 11 % 10
    if len(value) == 10:
        return digit([2, 4, 10, 3, 5, 9, 4, 6, 8]) == int(value[9])
    return digit([7, 2, 4, 10, 3, 5, 9, 4, 6, 8]) == int(value[10]) and digit([3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]) == int(value[11])


def public_url(value):
    p = urlparse(value)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
        return False
    return True
