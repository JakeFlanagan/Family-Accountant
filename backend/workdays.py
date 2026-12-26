"""Bank working days in England and Wales.

A payment due on a weekend or bank holiday doesn't move money that day:
benefits and pay arrive on the working day before, direct debits and
standing orders go on the working day after. One-off holidays (coronations,
jubilees) aren't included.
"""
from datetime import date, timedelta
from functools import lru_cache
from types import MappingProxyType


def _easter(year):
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def _first_monday(year, month):
    d = date(year, month, 1)
    return d + timedelta(days=(7 - d.weekday()) % 7)


def _last_monday(year, month):
    d = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=d.weekday())


@lru_cache(maxsize=None)
def bank_holidays(year):
    """{date: name} for the year's bank holidays."""
    days = {}

    def add(d, name):
        # One that falls on a weekend (or on another holiday) moves to the next free weekday.
        moved = d
        while moved.weekday() >= 5 or moved in days:
            moved += timedelta(days=1)
        days[moved] = name if moved == d else f"{name} (substitute day)"

    add(date(year, 1, 1), "New Year's Day")
    easter = _easter(year)
    days[easter - timedelta(days=2)] = "Good Friday"
    days[easter + timedelta(days=1)] = "Easter Monday"
    days[_first_monday(year, 5)] = "Early May bank holiday"
    days[_last_monday(year, 5)] = "Spring bank holiday"
    days[_last_monday(year, 8)] = "Summer bank holiday"
    add(date(year, 12, 25), "Christmas Day")
    add(date(year, 12, 26), "Boxing Day")
    return MappingProxyType(days)


def holiday_name(d):
    return bank_holidays(d.year).get(d)


def why_moved(due):
    """Why money due on this day didn't move that day."""
    return holiday_name(due) or ("weekend" if due.weekday() >= 5 else None)


def is_working_day(d):
    return d.weekday() < 5 and d not in bank_holidays(d.year)


def paid_on(d, early=False):
    """The day money due on d actually moves: the working day before when
    early (pay, benefits), otherwise the working day after."""
    step = timedelta(days=-1 if early else 1)
    while not is_working_day(d):
        d += step
    return d
