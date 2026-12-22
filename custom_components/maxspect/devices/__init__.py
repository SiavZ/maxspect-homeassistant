"""The products of this integration, by device type."""

from __future__ import annotations

from ..const import (
    DEVICE_TYPE_AQUARIUM_20, DEVICE_TYPE_AQUARIUM_SYS, DEVICE_TYPE_GYRE, DEVICE_TYPE_LED_6CH, DEVICE_TYPE_LED_8CH,
    DEVICE_TYPE_LED_E8,
)
from . import c20, e8, gyre, l165, mj2, tg
from .base import Product

PRODUCTS: dict[str, Product] = {
    DEVICE_TYPE_GYRE: gyre.PRODUCT,
    DEVICE_TYPE_LED_6CH: l165.PRODUCT,
    DEVICE_TYPE_LED_8CH: mj2.PRODUCT,
    DEVICE_TYPE_LED_E8: e8.PRODUCT,
    DEVICE_TYPE_AQUARIUM_20: c20.PRODUCT,
    DEVICE_TYPE_AQUARIUM_SYS: tg.PRODUCT,
}
