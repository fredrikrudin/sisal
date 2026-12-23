"""The two machine-readable lines on a passport's photo page (ICAO Doc 9303 part 4, size TD3).

Line 1: P, a type letter, the issuing state (3), then SURNAME<<GIVEN<NAMES. "<" is a filler.
Line 2: passport number (9) + check digit, nationality (3), birth date YYMMDD + check digit, sex,
        expiry date YYMMDD + check digit, optional data (14) + check digit, and a check digit over the whole.

In a Swedish passport the optional data is the holder's personnummer, 12 digits. Other countries use it as they like.
The lines are not signed: right check digits mean that they were read correctly, not that the passport is genuine.
Nothing here is stored, and the passport number is not kept in the result.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date


class PassportError(ValueError):
    """The lines are not a passport's, or were read wrongly."""


@dataclass(frozen=True)
class Passport:
    """What is compared with the person. Get one from parse()."""
    state: str                 # issuing state, "SWE" for Sweden ("D" for Germany)
    surnames: tuple[str, ...]
    given: tuple[str, ...]
    cut: bool                  # the name was too long for the line, so the last part can be shortened
    birth: str                 # YYMMDD; unknown parts are "<"
    expires: date
    optional: str              # the personnummer in a Swedish passport


def check_digit(text: str) -> int:
    """Weights 7, 3, 1. A to Z count as 10 to 35 and "<" as 0 (Doc 9303 part 3, 4.9)."""
    return sum((0 if c == "<" else int(c, 36)) * (7, 3, 1)[i % 3] for i, c in enumerate(text)) % 10


def parse(code: str) -> Passport:
    """Read both lines, 88 characters without a break between them."""
    if not re.fullmatch(r"P[A-Z0-9<]{87}", code):
        raise PassportError("Not the two lines of a passport")
    one, two = code[:44], code[44:]
    for text, digit in ((two[:9], two[9]), (two[13:19], two[19]), (two[21:27], two[27]),
                        (two[:10] + two[13:20] + two[21:43], two[43])):
        if digit != str(check_digit(text)):
            raise PassportError("A check digit is wrong")
    optional = two[28:42]
    if two[42] != str(check_digit(optional)) and not (two[42] == "<" and not optional.strip("<")):    # empty may have "<"
        raise PassportError("A check digit is wrong")
    try:
        y, m, d = (int(two[i:i + 2]) for i in (21, 23, 25))
        expires = date(2000 + y, m, d)                 # no passport is valid long enough for another century
    except ValueError:
        raise PassportError("The expiry date does not exist")
    surname, _, given = one[5:].partition("<<")
    parts = lambda s: tuple(p for p in s.split("<") if p)
    return Passport(one[2:5].strip("<"), parts(surname), parts(given), one[-1] != "<", two[13:19], expires, optional.strip("<"))


# How a letter can be written in the lines (Doc 9303 part 3, section 6). Other accents are just dropped.
_LETTERS = {"Å": ("AA", "A"), "Ä": ("AE", "A"), "Ö": ("OE", "O"), "Ü": ("UE", "UXX", "U"), "Ñ": ("N", "NXX"), "Ø": ("OE", "O"), "Æ": ("AE",),
            "ẞ": ("SS",), "ß": ("SS",), "Þ": ("TH",), "Ð": ("D",), "Đ": ("D",), "Ł": ("L",), "Œ": ("OE",), "İ": ("I",), "ı": ("I",)}


def _word_pattern(word: str) -> str:
    """A pattern for every way the word can be written in a passport."""
    out = ""
    for ch in word:
        if ch in _LETTERS:
            out += "(?:" + "|".join(_LETTERS[ch]) + ")"
        else:
            out += "".join(c for c in unicodedata.normalize("NFKD", ch) if "A" <= c <= "Z")
    return out


def same_name(name: str, p: Passport) -> bool:
    """Is every part of the name in the passport, with at least one surname and one given name?
    The passport may have more names. False is a reason to look, not proof of another person: names are written in
    many ways, and SISAL can hold a short form such as "Kim" for "Joakim"."""
    text = unicodedata.normalize("NFC", name)
    text = "".join(c if c in "ßı" else c.upper() for c in text)
    words = [w for w in map(_word_pattern, re.split(r"[\s\-‐‑.,]+", re.sub(r"['’`]", "", text))) if w]
    last = (p.given or p.surnames)[-1:] if p.cut else ()

    def found(pattern: str, parts: tuple[str, ...]) -> bool:
        return any(re.fullmatch(pattern, part) for part in parts)

    def shortened(pattern: str) -> bool:              # the cut part is the beginning of the word
        plain = re.sub(r"\(\?:(\w+)[^)]*\)", r"\1", pattern)
        return bool(last) and len(last[0]) > 1 and plain.startswith(last[0])

    if not words or not all(found(w, p.surnames + p.given) or shortened(w) for w in words):
        return False
    return any(found(w, p.surnames) for w in words) and (not p.given or any(found(w, p.given) or shortened(w) for w in words))
