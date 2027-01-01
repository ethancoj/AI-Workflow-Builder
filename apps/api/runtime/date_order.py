"""Keep date choices separate from calendar slot numbers."""
import re
from datetime import date

from .followups import clean


MONTHS = (
    "January Januari", "February Februari", "March Mac", "April", "May Mei", "June Jun",
    "July Julai", "August Ogos", "September", "October Oktober", "November", "December Disember",
)
NAMES = {alias: i for i, names in enumerate(MONTHS, 1)
         for word in names.lower().split() for alias in (word, word[:3])}
NAMES["sept"] = 9
NUMERIC = re.compile(r"(?<![\d/])\b(\d{1,2})/(\d{1,2})(?:/(\d{1,4}))?\b(?!/)")


def candidates(match, anchor):
    first, second, year = match.groups()
    if year and not re.fullmatch(r"20\d\d", year):
        return []
    result = []
    for day, month in ((int(first), int(second)), (int(second), int(first))):
        y = int(year) if year else anchor.year + ((month, day) < (anchor.month, anchor.day))
        try:
            value = date(y, month, day)
        except ValueError:
            continue
        if value not in result:
            result.append(value)
    return result


def prompt(pair, ms=False):
    def label(iso):
        d = date.fromisoformat(iso)
        month = MONTHS[d.month - 1].split()[-1 if ms else 0]
        return f"{d.day} {month} {d.year}"

    first, second = map(label, pair)
    if ms:
        return f"Maksud awak {first} atau {second} ya? Balas nama bulan pun boleh."
    return f"Just to check, did you mean {first} or {second}? You can reply with just the month."


def selected(text, pair):
    """Interpret only a complete answer to the preceding question."""
    key = re.sub(r"^(?:i mean|i meant|maksud saya|bulan) ", "", clean(text))
    if key in {"1", "first", "first one", "yang pertama", "pertama", "d/m", "dd/mm", "day first"}:
        return pair[0]
    if key in {"2", "second", "second one", "yang kedua", "kedua", "m/d", "mm/dd", "month first"}:
        return pair[1]
    for iso in pair:
        d = date.fromisoformat(iso)
        for name, number in NAMES.items():
            if number == d.month and re.fullmatch(
                rf"(?:(?:yang |yg )?{name}|0?{d.day}(?:st|nd|rd|th)? {name}|{name} 0?{d.day})(?: {d.year})?", key
            ):
                return iso
    return None
