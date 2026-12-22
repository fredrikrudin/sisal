"""Swedish personnummer and samordningsnummer: one validator for every input.

Rules (folkbokföringslagen 18 and 18 a §§, Skatteverket SKV 704):
  * Birth date YYMMDD or YYYYMMDD, a three-digit birth number and one check digit.
  * In the ten-digit form the separator is "-", or "+" from the year the person turns 100.
  * The check digit is the Luhn (mod 10) sum of the ten-digit form YYMMDDNNN.
  * The birth number's last digit is odd for men and even for women.
  * A samordningsnummer adds 60 to the day of birth (61 to 91).
  * The birth date must be a real date and not in the future.

The browser has the same rules in frontend/src/lib/personnummer.ts for quick feedback;
the server always has the final say. Both are tested against tests/personnummer_vectors.json.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

_FORM = re.compile(r"^(\d{2})?(\d{2})(\d{2})(\d{2})([-+]?)(\d{3})(\d)$")


class PersonnummerError(ValueError):
    """The value is not a valid personnummer or samordningsnummer. The message says why."""


@dataclass(frozen=True)
class Personnummer:
    """A checked personnummer or samordningsnummer. Get one from parse()."""
    birth_date: date
    birth_number: str          # three digits
    check: str
    coordination: bool         # samordningsnummer

    @property
    def digits(self) -> str:
        """YYYYMMDDNNNC: the one stored and indexed form (the day +60 kept for a samordningsnummer)."""
        day = self.birth_date.day + (60 if self.coordination else 0)
        return f"{self.birth_date.year:04d}{self.birth_date.month:02d}{day:02d}{self.birth_number}{self.check}"

    @property
    def formatted(self) -> str:
        """YYYYMMDD-NNNC, for showing."""
        d = self.digits
        return f"{d[:8]}-{d[8:]}"

    @property
    def masked(self) -> str:
        """YYYYMMDD-X**X."""
        d = self.digits
        return f"{d[:8]}-{d[8]}**{d[11]}"

    @property
    def sex(self) -> str:
        """'male' or 'female', from the last digit of the birth number."""
        return "male" if int(self.birth_number[2]) % 2 else "female"


def luhn_ok(ten: str) -> bool:
    """Is the check digit right? Takes the ten digits YYMMDDNNNC."""
    total = 0
    for i, ch in enumerate(ten):
        n = int(ch) * (2 if i % 2 == 0 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def parse(value: str, today: date | None = None) -> Personnummer:
    """Check a personnummer in any accepted form. Raises PersonnummerError with a message for the user.

    today can be set in tests; it decides the century of a ten-digit number.
    """
    today = today or date.today()
    s = unicodedata.normalize("NFKC", value or "").strip().replace(" ", "")
    m = _FORM.match(s)
    if not m:
        raise PersonnummerError("Write it as YYYYMMDD-NNNN (12 digits) or YYMMDD-NNNN")
    cc, yy, mm, dd, sep, nnn, c = m.groups()
    if cc and sep == "+":
        raise PersonnummerError("Use + only in the ten-digit form")
    if not luhn_ok(yy + mm + dd + nnn + c):
        raise PersonnummerError("The check digit does not match. Check for a typo")
    day = int(dd)
    coordination = day > 60
    if coordination:
        day -= 60
    month = int(mm)
    if cc:
        year = int(cc + yy)
    else:                                      # ten digits: the century follows from - or +
        year = (today.year // 100) * 100 + int(yy)
        if year > today.year or (year == today.year and (month, day) > (today.month, today.day)):
            year -= 100
        if sep == "+":
            year -= 100
    try:
        born = date(year, month, day)
    except ValueError:
        raise PersonnummerError("The birth date does not exist" + (" (samordningsnummer: day minus 60)" if coordination else ""))
    if born > today:
        raise PersonnummerError("The birth date is in the future")
    if born.year < today.year - 130:
        raise PersonnummerError("The birth date is too far back")
    return Personnummer(born, nnn, c, coordination)


def is_valid(value: str, today: date | None = None) -> bool:
    """As parse(), but only yes or no."""
    try:
        parse(value, today)
        return True
    except PersonnummerError:
        return False
