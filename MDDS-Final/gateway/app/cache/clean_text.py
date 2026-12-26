"""Step 1 for text: clean the claim, so the same claim always gives the same hash.

Example: "FREE  Fuel for 30 days!!" -> "free fuel for 30 days"

Only differences that never
change the meaning are removed: numbers, negations, inner punctuation and "?" stay.
"""
import re
import unicodedata

# Arabic keyboard letters -> the Urdu letters that look the same.
_LETTERS = str.maketrans({
    "\u064a": "\u06cc",  # yeh
    "\u0649": "\u06cc",  # alef maksura
    "\u0643": "\u06a9",  # kaf
    "\u0647": "\u06c1",  # heh
    "\u06d4": ".",       # Urdu full stop
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-",
})
# Zero-width marks, tatweel and optional vowel signs.
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060\ufeff\u00ad\u0640\u064b-\u0652\u0670]")
_SPACE = re.compile(r"\s+")


def _ascii_digits(text: str) -> str:
    return "".join(str(unicodedata.digit(c)) if c.isdecimal() else c for c in text)


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_LETTERS)
    text = _ascii_digits(_INVISIBLE.sub("", text)).casefold()
    text = _SPACE.sub(" ", text).strip()
    stripped = text.strip("\"' ").rstrip(".! \"'")
    return stripped or text
