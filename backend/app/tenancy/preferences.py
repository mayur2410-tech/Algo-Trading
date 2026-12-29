"""The preferences a user can hold, their defaults and their allowed values."""

from zoneinfo import available_timezones

DEFAULTS = {"theme": "system", "timezone": "Asia/Kolkata"}


def is_valid(key: str, value: str) -> bool:
    if key == "theme":
        return value in {"system", "light", "dark"}
    if key == "timezone":
        return value in available_timezones()
    return False
