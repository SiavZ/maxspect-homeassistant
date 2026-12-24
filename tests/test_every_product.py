"""Every product as it is registered: set up in a real Home Assistant with made-up cloud values."""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
import yaml

from homeassistant.components.light.reproduce_state import async_reproduce_states
from homeassistant.helpers import device_registry as dr, entity_registry as er

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.maxspect.api import changed_elsewhere
from custom_components.maxspect.const import (
    CONF_CLOUD_PRODUCT_KEY, DEVICE_TYPE_AQUARIUM_20, DEVICE_TYPE_AQUARIUM_SYS, DEVICE_TYPE_GYRE, DEVICE_TYPE_LED_6CH,
    DEVICE_TYPE_LED_8CH, DEVICE_TYPE_LED_E8, DOMAIN, PRODUCT_KEY_TO_DEVICE_TYPE,
)
from custom_components.maxspect.devices import PRODUCTS
from custom_components.maxspect.devices.values import encode

from . import test_device_c20, test_device_e8, test_device_l165, test_device_mj2, test_device_tg
from .conftest import GYRE_CONFIG_DATA, setup_integration

COMPONENT = Path(__file__).parent.parent / "custom_components" / "maxspect"
DAY = {"points": [{"time": "08:00", "level": 0}, {"time": "12:00:00", "level": 50}]}
EASY = {"mode": "auto", "species": "sps"}

# What the device reports, and one call of each of its actions.
CASES = {
    DEVICE_TYPE_LED_6CH: (test_device_l165.lamp(mode=1), {
        "set_schedule": {**DAY, "color_temperature": "16000K"}, "easy_setup": EASY,
        "preview_light": {"values": [1, 2, 3, 4, 5, 6]}, "start_demo": {},
    }),
    DEVICE_TYPE_LED_8CH: (test_device_mj2.lamp(1), {
        "set_schedule": {**DAY, "color_temperature": "9"}, "easy_setup": EASY, "adjust_schedule": {"move": -30},
        "adjust_brightness": {"brightness": 5}, "set_photo_light": {"values": [1, 2, 3, 4, 5, 6]},
        "preview_light": {"values": [1, 2, 3, 4, 5, 6]}, "start_demo": {"time": "06:00:00"},
    }),
    DEVICE_TYPE_LED_E8: (test_device_e8.lamp(1), {
        "set_schedule": {**DAY, "color_temperature": "9"}, "easy_setup": EASY, "adjust_schedule": {"stretch": 30},
        "adjust_brightness": {"brightness": 5}, "set_photo_light": {"values": [1, 2, 3, 4, 5, 6, 7, 8]},
        "set_cloud_pattern": {"season": "Summer", "region": "Bali"}, "start_demo": {"loop": True},
        "preview_light": {"values": [1, 2, 3, 4, 5, 6, 7, 8]},
    }),
    DEVICE_TYPE_AQUARIUM_20: (test_device_c20.RUNNING, {}),
    DEVICE_TYPE_AQUARIUM_SYS: (test_device_tg.NORMAL, {
        "set_wave_pumps": {"mode_a": "Pulsing", "flow_a": 50, "time_a": "1", "mode_b": "Synchronized", "flow_b": -50},
    }),
}
MODES = {"adjust_brightness": 0, "set_photo_light": 3}  # every other action of a light works in mode Auto


async def _setup(hass, cloud, device_type: str, **changes) -> MockConfigEntry:
    product = PRODUCTS[device_type]
    cloud.async_get_device_status = AsyncMock(
        return_value={"attr": encode(product, {**CASES[device_type][0], **changes})}
    )
    key = next(key for key, value in PRODUCT_KEY_TO_DEVICE_TYPE.items() if value == device_type)
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="lamp", data={**GYRE_CONFIG_DATA, CONF_CLOUD_PRODUCT_KEY: key},
        options={"clock_sync": False},
    )
    await setup_integration(hass, entry)
    return entry


def _check_entities(hass, entry, caplog) -> list[er.RegistryEntry]:
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    names = [(entity.domain, entity.name or entity.original_name) for entity in entities]
    assert len(set(names)) == len(names)
    assert all(name for _, name in names)
    shown = [entity for entity in entities if entity.disabled_by is None]
    assert all(hass.states.get(entity.entity_id) for entity in shown)
    assert not [
        record.getMessage() for record in caplog.records
        if record.levelname in ("WARNING", "ERROR") and "loader" not in record.name
        and not record.getMessage().startswith("Executing ")  # asyncio on a busy computer
    ]
    return entities


@pytest.mark.parametrize("device_type", CASES)
async def test_every_entity_is_created(hass, mock_gizwits_cloud, caplog, device_type) -> None:
    entry = await _setup(hass, mock_gizwits_cloud, device_type)
    entities = _check_entities(hass, entry, caplog)
    product = PRODUCTS[device_type]
    expected = [item for item in product.entities if item.exists(entry.runtime_data.attrs)]
    assert len(entities) == len(expected) + 1  # and the power switch
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.model.isascii()


async def test_every_entity_of_the_pump_is_created(
    hass, gyre_config_entry, mock_maxspect_client, mock_gizwits_cloud, caplog
) -> None:
    await setup_integration(hass, gyre_config_entry)
    entities = {entity.unique_id for entity in _check_entities(hass, gyre_config_entry, caplog)}
    assert {f"{gyre_config_entry.unique_id}_{item.key}" for item in PRODUCTS[DEVICE_TYPE_GYRE].entities} <= entities


@pytest.mark.parametrize(
    ("device_type", "action"), [(device_type, action) for device_type, (_, calls) in CASES.items() for action in calls]
)
async def test_every_action_can_be_called(hass, mock_gizwits_cloud, device_type, action) -> None:
    mode = {} if device_type == DEVICE_TYPE_AQUARIUM_SYS else {
        "mode" if device_type == DEVICE_TYPE_LED_6CH else "MODE": MODES.get(action, 1)
    }
    entry = await _setup(hass, mock_gizwits_cloud, device_type, **mode)
    power = er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{entry.unique_id}_power")
    await hass.services.async_call(
        DOMAIN, action, {"entity_id": power, **CASES[device_type][1][action]}, blocking=True
    )
    mock_gizwits_cloud.async_set_attrs.assert_awaited()


async def test_scene_brings_back_an_effect_without_a_color(hass, mock_gizwits_cloud) -> None:
    await _setup(hass, mock_gizwits_cloud, DEVICE_TYPE_LED_E8, MODE=0, RGB=test_device_e8.RAINBOW)
    light = next(state for state in hass.states.async_all("light") if state.entity_id.endswith("mood_light"))
    assert light.attributes["effect"] == "Breathing Rainbow"
    await hass.services.async_call("light", "turn_off", {"entity_id": light.entity_id}, blocking=True)
    assert hass.states.get(light.entity_id).state == "off"
    await async_reproduce_states(hass, [light])
    assert hass.states.get(light.entity_id).attributes["effect"] == "Breathing Rainbow"


def _fields(schema: object) -> dict[str, bool]:
    """Field: required or not."""
    if isinstance(schema, vol.Schema):
        schema = schema.schema
    if isinstance(schema, vol.All):
        schema = schema.validators[0]
    return {str(key): isinstance(key, vol.Required) for key in schema}


def test_the_form_of_every_action_fits_its_fields() -> None:
    forms = yaml.safe_load((COMPONENT / "services.yaml").read_text())
    ordered: dict[str, dict[str, list[bool]]] = {}
    for device_type, product in PRODUCTS.items():
        if device_type in CASES:
            assert set(CASES[device_type][1]) == set(product.actions)
        for name, action in product.actions.items():
            for key, required in _fields(action.schema).items():
                ordered.setdefault(name, {}).setdefault(key, []).append(required)
    assert {name: {key: all(value) for key, value in fields.items()} for name, fields in ordered.items()} == {
        name: {key: field.get("required", False) for key, field in form["fields"].items()}
        for name, form in forms.items()
    }
    for file in ("strings.json", "translations/en.json"):
        texts = json.loads((COMPONENT / file).read_text())["services"]
        assert {name: set(form["fields"]) for name, form in forms.items()} == {
            name: set(text["fields"]) for name, text in texts.items()
        }


def test_refusal_names_the_refresh_button_as_it_is_shown() -> None:
    text = changed_elsewhere({"Time_Feed": 15}, {"Time_Feed": 60}, [{"Time_Feed": 10}])
    for file in ("strings.json", "translations/en.json"):
        name = json.loads((COMPONENT / file).read_text())["entity"]["button"]["refresh_program"]["name"]
        assert f'"{name}" can help' in text


def test_the_examples_in_the_forms_are_accepted() -> None:
    forms = yaml.safe_load((COMPONENT / "services.yaml").read_text())
    for name, form in forms.items():
        for key, field in form["fields"].items():
            if "example" not in field or key == "values":  # how many values there are depends on the lamp
                continue
            value = json.loads(field["example"])
            for product in PRODUCTS.values():
                if name in product.actions:
                    schema = product.actions[name].schema
                    fields = {vol.Marker(marker).schema: check for marker, check in schema.schema.items()}
                    vol.Schema(fields[key])(value)


def test_the_examples_in_the_readme_are_accepted() -> None:
    readme = (COMPONENT.parent.parent / "README.md").read_text()
    calls = [yaml.safe_load(text) for text in re.findall(r"```yaml\n(action: .*?)```", readme, re.S)]
    named = set(re.findall(r"`maxspect\.(\w+)`", readme))
    assert named == {name for product in PRODUCTS.values() for name in product.actions}
    for call in calls:
        name = call["action"].removeprefix("maxspect.")
        assert call["target"]["entity_id"].startswith("switch.")
        accepted = 0
        for product in PRODUCTS.values():
            if name in product.actions:
                try:
                    vol.Schema(product.actions[name].schema)(call["data"])
                    accepted += 1
                except vol.Invalid:
                    pass  # six values do not fit a lamp with eight channels
        assert accepted, name
