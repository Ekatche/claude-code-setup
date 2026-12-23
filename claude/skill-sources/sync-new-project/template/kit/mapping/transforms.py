"""Registry of the named pure functions a mapping file can apply to a value."""

import re
from collections.abc import Callable
from datetime import date

from kit.errors import ContractError, RowRejected

Transform = Callable[[str], str]

# Spaces accepted between groups of three digits: plain, no-break, narrow no-break.
_SPACES = " \u00a0\u202f"
_NUMBER = re.compile(
    rf"(?P<sign>-?)(?P<whole>[0-9]{{1,3}}(?:[{_SPACES}][0-9]{{3}})+|[0-9]+)"
    r"(?:[.,](?P<fraction>[0-9]+))?"
)
_DATES = (
    re.compile(r"(?P<day>[0-9]{2})/(?P<month>[0-9]{2})/(?P<year>[0-9]{4})"),
    re.compile(r"(?P<year>[0-9]{4})-(?P<month>[0-9]{2})-(?P<day>[0-9]{2})"),
)

_REGISTRY: dict[str, Transform] = {}


def register(name: str) -> Callable[[Transform], Transform]:
    """Register a transform under the name mapping files use.

    Args:
        name: Unique name of the transform.

    Returns:
        A decorator that registers the function and returns it unchanged.

    Raises:
        ContractError: The name is already taken.
    """

    def decorate(transform: Transform) -> Transform:
        if name in _REGISTRY:
            raise ContractError([f"transform '{name}' is already registered"])
        _REGISTRY[name] = transform
        return transform

    return decorate


def get(name: str) -> Transform:
    """Return a registered transform.

    Args:
        name: Name of the transform.

    Returns:
        The function registered under that name.

    Raises:
        ContractError: No transform has that name.
    """
    try:
        return _REGISTRY[name]
    except KeyError:
        raise ContractError([f"unknown transform '{name}'"]) from None


def names() -> frozenset[str]:
    """Return the names of the registered transforms."""
    return frozenset(_REGISTRY)


register("trim")(str.strip)
register("upper")(str.upper)
register("lower")(str.lower)


@register("collapse_spaces")
def _collapse_spaces(value: str) -> str:
    """Replace every run of whitespace by one space and drop the outer ones."""
    return " ".join(value.split())


@register("to_number")
def _to_number(value: str) -> str:
    """Return a canonical decimal string; both `.` and `,` are decimal marks."""
    match = _NUMBER.fullmatch(value)
    if match is None:
        raise RowRejected("invalid_number", "not a decimal number")
    # Text only: float or Decimal arithmetic would round long amounts.
    whole = "".join(match["whole"].split()).lstrip("0") or "0"
    fraction = (match["fraction"] or "").rstrip("0")
    number = f"{whole}.{fraction}" if fraction else whole
    return number if number == "0" else match["sign"] + number


@register("to_iso_date")
def _to_iso_date(value: str) -> str:
    """Return `YYYY-MM-DD` from `DD/MM/YYYY` or `YYYY-MM-DD`."""
    for pattern in _DATES:
        match = pattern.fullmatch(value)
        if match is None:
            continue
        try:
            return date(int(match["year"]), int(match["month"]), int(match["day"])).isoformat()
        except ValueError:
            break
    raise RowRejected("invalid_date", "not a date written DD/MM/YYYY or YYYY-MM-DD")
