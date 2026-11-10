"""Exact UI-only MB/GB parsing shared by size controls."""

from decimal import Decimal, InvalidOperation, localcontext
import re

MIN_LARGE_FILE_THRESHOLD_BYTES = 1024**2
MAX_LARGE_FILE_THRESHOLD_BYTES = 100_000 * 1024**3
_PATTERN = re.compile(r"^\s*(\d+(?:\.\d{1,6})?)\s*(MB|GB)\s*$", re.IGNORECASE)
_NUMBER = re.compile(r"^\d+(?:\.\d{1,30})?$")


def parse_minimum_size(number, unit):
    """Empty/zero disables the filter; positive sizes preserve exact byte rules."""
    number = number.strip()
    if not number:
        return 0
    if unit not in ("MB", "GB") or len(number) > 64 or not _NUMBER.fullmatch(number):
        raise ValueError("Enter a numeric size and choose MB or GB; clear the value for Any size.")
    with localcontext() as context:
        context.prec = 64
        exact = Decimal(number) * (1024**2 if unit == "MB" else 1024**3)
    if exact == 0:
        return 0
    if exact != exact.to_integral_value():
        raise ValueError("The minimum size must resolve to whole bytes, for example 1 MB or 1.5 GB.")
    if not MIN_LARGE_FILE_THRESHOLD_BYTES <= exact <= MAX_LARGE_FILE_THRESHOLD_BYTES:
        raise ValueError("Choose at least 1 MB and no more than 100,000 GB, or clear for Any size.")
    return int(exact)


def format_minimum_number(value, unit):
    if not value:
        return ""
    with localcontext() as context:
        context.prec = 64
        number = format(Decimal(value) / Decimal(1024**2 if unit == "MB" else 1024**3), "f")
    return number.rstrip("0").rstrip(".") if "." in number else number


def format_large_threshold(threshold_bytes):
    divisor, unit = (1024**3, "GB") if threshold_bytes >= 1024**3 else (1024**2, "MB")
    value = format(Decimal(threshold_bytes) / Decimal(divisor), "f")
    if "." in value:
        value = value.rstrip("0").rstrip(".")
    return f"{value} {unit}"


def parse_large_threshold(text):
    if len(text) > 64:
        raise ValueError("Enter a size from 1 MB through 100,000 GB, including its unit.")
    match = _PATTERN.fullmatch(text)
    if match is None:
        raise ValueError("Enter a size with units, for example 100 MB or 1.5 GB.")
    try:
        amount = Decimal(match.group(1))
    except InvalidOperation as error:
        raise ValueError("Enter a valid numeric size.") from error
    exact = amount * (1024**3 if match.group(2).upper() == "GB" else 1024**2)
    if exact != exact.to_integral_value():
        raise ValueError("The size must resolve to a whole number of bytes.")
    value = int(exact)
    if not MIN_LARGE_FILE_THRESHOLD_BYTES <= value <= MAX_LARGE_FILE_THRESHOLD_BYTES:
        raise ValueError("The large-file threshold must be from 1 MB through 100,000 GB.")
    return value
