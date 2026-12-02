"""Shared display primitives for Rana information dialogs."""

from dataclasses import dataclass
from typing import Any, Optional

from rana_qgis_plugin.utils.time import format_activity_timestamp_str


@dataclass
class FieldValue:
    """A display value that records missing or invalid source data."""

    value: Any = None
    error: bool = False
    error_msg: str = ""

    @staticmethod
    def from_dict(data: Optional[dict], key: str, default: Any = None) -> "FieldValue":
        """Safely extract a value from a dictionary."""
        if data is None:
            return FieldValue(default, True, "Source unavailable")
        if key not in data:
            return FieldValue(default, True, f"Missing key: {key}")
        return FieldValue(data[key])


@dataclass
class InfoRow:
    """One label/value pair in the More Information box."""

    key: str
    value: FieldValue


@dataclass
class InfoSection:
    """A titled group of More Information rows."""

    title: str
    rows: list[InfoRow]


def parse_timestamp(value: Any) -> FieldValue:
    """Parse an API timestamp while preserving an error state."""
    if not value:
        return FieldValue(value, True)
    try:
        return FieldValue(format_activity_timestamp_str(value))
    except (TypeError, ValueError, OverflowError) as error:
        return FieldValue(value, True, str(error))


def parse_username(user: dict | None) -> FieldValue:
    """Build a display name from a user object."""
    if user is None:
        return FieldValue(None, True, "Source unavailable")
    given = FieldValue.from_dict(user, "given_name", "")
    family = FieldValue.from_dict(user, "family_name", "")
    name = f"{given.value} {family.value}".strip() or None
    return FieldValue(
        name, given.error or family.error, given.error_msg or family.error_msg
    )
