"""Between the values of the cloud and the values the product modules use."""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite
from typing import Any

from .base import Product, refuse

# Never stored, shown, logged or sent.
SECRET_NAMES = frozenset({"password", "Password"})


def decode_value(product: Product, name: str, value: Any) -> Any:
    """One reported value, or None when it cannot be right."""
    if name in SECRET_NAMES or value is None:
        return None
    if name in product.texts:
        return value if isinstance(value, str) else None
    if (length := product.blobs.get(name)) is not None:
        try:
            data = bytes.fromhex(value)
        except (TypeError, ValueError):
            return None
        return data if len(data) == length else None
    if name in product.bools:
        return {"0": False, "1": True, "false": False, "true": True}.get(str(value).lower())
    if (names := product.enums.get(name)) is not None and value in names:
        return names.index(value)
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not isfinite(number):
        return None
    if name in product.floats:
        return number
    if not number.is_integer() or (names is not None and not 0 <= number < len(names)):
        return None
    return int(number)


def decode(product: Product, raw: Mapping[str, Any]) -> dict[str, Any]:
    """All values that are known."""
    values = {name: decode_value(product, name, value) for name, value in raw.items()}
    return {name: value for name, value in values.items() if value is not None}


def encode(product: Product, changes: Mapping[str, Any]) -> dict[str, Any]:
    """What the cloud must get. Keys that start with "_" stay in Home Assistant."""
    return {
        name: _encode_value(product, name, value)
        for name, value in changes.items()
        if not name.startswith("_")
    }


def _encode_value(product: Product, name: str, value: Any) -> Any:
    if (length := product.blobs.get(name)) is not None:
        if not isinstance(value, (bytes, bytearray)) or len(value) > length:
            refuse(f"The new value for {name} does not fit the device.")
        return value.ljust(length, b"\0").hex()
    # A hex text would pass as a number below.
    known = None if isinstance(value, str) or name in product.texts else decode_value(
        product, name, int(value) if isinstance(value, bool) else value
    )
    if known is None:
        refuse(f"The new value for {name} is not valid.")
    names = product.enums.get(name)
    return names[known] if names else known
