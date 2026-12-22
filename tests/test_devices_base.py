"""The description classes every product module builds on."""

import pytest

from homeassistant.exceptions import ServiceValidationError

from custom_components.maxspect.devices.base import (
    BinarySensor, Button, Light, Number, Product, Select, Sensor, Switch, Time, refuse,
)


@pytest.mark.parametrize(
    "kind", [BinarySensor, Button, Light, Number, Select, Sensor, Switch, Time]
)
def test_description_defaults(kind) -> None:
    item = kind(key="x", name="X")
    assert item.read({}) is None
    assert item.write is None
    assert item.usable({}) and item.exists({})


def test_product_defaults() -> None:
    product = Product(entities=(), is_on=lambda attrs: None, power=lambda attrs, on: {})
    assert product.info({}) == product.remember({}) == product.actions == {}
    assert product.poll({}) is None and product.follow_up({}, {}) is None


def test_refuse() -> None:
    with pytest.raises(ServiceValidationError, match="The lamp is off"):
        refuse("The lamp is off. Turn it on first.")
