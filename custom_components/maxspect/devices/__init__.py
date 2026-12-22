"""The products of this integration, by device type."""

from __future__ import annotations

from ..const import DEVICE_TYPE_GYRE
from . import gyre
from .base import Product

PRODUCTS: dict[str, Product] = {
    DEVICE_TYPE_GYRE: gyre.PRODUCT,
}
