"""The Gyre product: program encoding, entities and actions.

Expected bytes follow the app's writers JointManualGyreData and JointAutoGyreData
(ParseCoolDataUtil.java:365-569), or were captured from a real pump (MAXSPECT_PROTOCOL.MD).
"""

from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

import pytest
import voluptuous as vol

from homeassistant.exceptions import ServiceValidationError

from custom_components.maxspect.devices.gyre import _PRESETS, PRODUCT
from custom_components.maxspect.gyre_program import decode_program, encode_program

ENTITIES = {entity.key: entity for entity in PRODUCT.entities}

# One valid block per pattern: ParseCoolDataUtil.java:368-370, 390-397, 417-425.
BLOCKS = {0: "000003", 1: "01010a44", 2: "0200050f", 3: "0301084a81000644c1", 4: "040106"}
# Allowed links of pump B: GosApplication.java:287-296.
LINKS = {0: (), 1: (5, 6, 7), 2: (5, 6, 7, 8), 3: (5, 6, 7), 4: (5, 6)}
# The app's reader keeps these too (ParseCoolDataUtil.java:365-569), but it offers no way to make them.
READ_ONLY = {(0, 5), (0, 6), (1, 8)}

# MAXSPECT_PROTOCOL.MD:325-331 and :341
CAPTURED_AUTO = (
    "3104" "010000040105060105" "020600040108060108"
    "030a00" "03010a4a4a000a4444" "03010a4a4a000a4444" "041200040108050108"
)
CAPTURED_MANUAL = "0801010a4405010a00"

CONSTANT = "06000105000003"  # A +50 %, B -30 %
ALTERNATING = "0e0301084a4a00064481" "0501070004"  # A +80/-60 %, B linked +70/-40 %


def pad(value: str, length: int) -> bytes:
    return bytes.fromhex(value).ljust(length, b"\0")


def flow(value: str = CONSTANT, **attrs) -> dict:
    return {"Mode": 0, "Manual": pad(value, 62), **attrs}


def write(key: str, attrs: dict, value=None):
    return ENTITIES[key].write(attrs, value)


def act(name: str, attrs: dict, **data):
    action = PRODUCT.actions[name]
    return action.build(attrs, action.schema(data))


# -- Program encoding --------------------------------------------------


def test_every_pattern_pair_survives_decode_and_encode():
    for a in BLOCKS:
        for b in range(9):
            block_b = BLOCKS.get(b) or f"{b:02x}0107" + ("0004" if a == 3 else "")
            body = bytes.fromhex(BLOCKS[a] + block_b)
            value = pad(bytes([len(body)]).hex() + body.hex(), 62)
            entries = decode_program(value, scheduled=False)
            if b < 5 or b in LINKS[a]:
                assert encode_program(entries, scheduled=False) == value, (a, b)
            elif (a, b) in READ_ONLY:
                assert entries[0]["b"]["pattern_code"] == b
                with pytest.raises(ValueError, match="Pump B cannot use"):
                    encode_program(entries, scheduled=False)
            else:
                assert entries == [], (a, b)


def test_captured_and_built_in_schedules_survive_decode_and_encode():
    for raw in (CAPTURED_AUTO, *_PRESETS):
        entries = decode_program(raw, scheduled=True)
        assert entries
        assert encode_program(entries, scheduled=True) == pad(raw, 781)


def test_captured_manual_loses_only_the_extra_zero_in_its_length():
    entries = decode_program(CAPTURED_MANUAL, scheduled=False)
    assert encode_program(entries, scheduled=False) == pad("0701010a4405010a", 62)


def test_times_are_decoded():
    # SetPumpDataDialog.java:415-463; unit and number: ParseCoolDataUtil.java:120-129
    pumps = decode_program("0d0301084a81000644c1" "0100050f", scheduled=False)[0]
    assert {key: pumps["a"][key] for key in ("ramp_up", "ramp_down", "hold_high", "hold_low")} == {
        "ramp_up": 10, "ramp_down": 60, "hold_high": 4, "hold_low": 3600,
    }
    assert pumps["b"]["pulse_time"] == 1.5


def test_largest_schedule_fits_the_length_byte():
    block = "0301084a4a00064444"
    slots = "".join(f"{n + 1:02x}{n:02x}00{block}{block}" for n in range(12))
    value = pad("fd0c" + slots, 781)
    entries = decode_program(value, scheduled=True)
    assert encode_program(entries, scheduled=True) == value
    with pytest.raises(ValueError, match="1 to 12"):
        encode_program([*entries, {**entries[0], "minute": 1200}], scheduled=True)


# -- Entities ----------------------------------------------------------


def test_values_are_unknown_until_the_pump_reports_them():
    assert all(entity.read({}) is None for entity in PRODUCT.entities)
    assert PRODUCT.is_on({}) is None


def test_reads():
    attrs = flow(ALTERNATING, Time_Feed=15, Model_A=0, Model_B=1)
    assert {key: ENTITIES[key].read(attrs) for key in ENTITIES if ENTITIES[key].read(attrs) is not None} == {
        "run_mode": "Water movement",
        "pump_a_pattern": "Alternating", "pump_b_pattern": "Synchronized",
        "pump_a_speed": 80, "pump_b_speed": 70,
        "feeding_duration": 15, "pump_a_model": "XF330CE", "pump_b_model": "XF350CE",
    }


def test_simple_writes():
    attrs = {"Mode": 1, "Model_A": 0, "Model_B": 1}
    # DashBoardFragment.java:583-587, 609-613
    assert write("run_mode", attrs, "Water movement") == {"Mode": 0}
    assert write("run_mode", attrs, "User program") == {"Mode": 1}
    assert write("feeding_duration", attrs, 30.0) == {"Time_Feed": 30}
    # SystemSettingFragment.java:506, 540, 577-593
    assert write("reset_cleaning_reminder", attrs) == {"Wash": 90}
    assert write("factory_reset", attrs) == {"Factory_Settings": 1}
    assert write("pump_a_model", attrs, "XF350CE") == {"Model_A": 1, "Model_B": 1}
    assert write("pump_b_model", attrs, "XF330CE") == {"Model_A": 0, "Model_B": 0}
    assert ENTITIES["factory_reset"].entity_registry_enabled_default is False


def test_clock_uses_local_time():
    # CoolShadowControlActivity.java:2056
    with patch(
        "custom_components.maxspect.devices.gyre.dt_util.now",
        return_value=datetime(2026, 12, 22, 14, 5, 9),
    ):
        assert write("sync_clock", {"Mode": 0}) == {"Time": bytes.fromhex("001a0c160e0509")}


def test_model_needs_both_reported_models():
    with pytest.raises(ServiceValidationError, match="both pump models"):
        write("pump_a_model", {"Mode": 0, "Model_A": 0}, "XF350CE")


@pytest.mark.parametrize("mode", [None, 2, 3])
def test_nothing_but_power_is_written_while_off_feeding_or_unknown(mode):
    attrs = flow(Time_Feed=5, Model_A=0, Model_B=0)
    attrs.pop("Mode")
    if mode is not None:
        attrs["Mode"] = mode
    values = {
        "run_mode": "User program", "pump_a_pattern": "Random", "pump_b_pattern": "Random",
        "pump_a_speed": 40, "pump_b_speed": 40, "feeding_duration": 10,
        "pump_a_model": "XF350CE", "pump_b_model": "XF350CE",
    }
    for key in ENTITIES:
        with pytest.raises(ServiceValidationError):
            write(key, attrs, values.get(key))
    pump = {"pattern": "Constant speed", "speed": 50}
    with pytest.raises(ServiceValidationError):
        act("set_gyre_flow", attrs, pump_a=pump, pump_b=pump)
    with pytest.raises(ServiceValidationError):
        act("set_gyre_schedule", attrs, preset=1)

    assert PRODUCT.power(attrs, False) == {"Mode": 3}
    if mode == 3:
        assert PRODUCT.power(attrs, True) == {"Mode": 5}
    else:
        with pytest.raises(ServiceValidationError):
            PRODUCT.power(attrs, True)


def test_speed_changes_only_its_own_bytes():
    assert write("pump_b_speed", flow(), 0.0) == {"Manual": pad("06000105000000", 62)}
    assert write("pump_a_speed", flow(ALTERNATING), -50.0) == {
        "Manual": pad("0e0300054a4a00064481" "0501070004", 62)
    }


@pytest.mark.parametrize(("value", "key", "speed"), [
    (CONSTANT, "pump_a_speed", 55),
    ("0701010a0f070108", "pump_a_speed", 10),  # pulsing: SetPumpDataDialog.java:393-412
    ("0701010a0f070108", "pump_b_speed", 0),  # linked to pulsing: :97-103
    (ALTERNATING, "pump_a_speed", -60),  # not above the lowest speed: :156-180
    (ALTERNATING, "pump_b_speed", -100),  # :320-341
])
def test_speeds_the_app_does_not_offer_are_refused(value, key, speed):
    with pytest.raises(ServiceValidationError):
        write(key, flow(value), speed)


@pytest.mark.parametrize("value", [
    "0701010a03000105",  # pulse time 0.3 s
    "0c0301054a4a01064444000105",  # lowest above highest speed
    "06040101000105",  # random at 10 %
])
def test_a_stored_part_the_app_cannot_write_is_refused(value):
    assert decode_program(pad(value, 62), scheduled=False)
    with pytest.raises(ServiceValidationError):
        write("pump_b_speed", flow(value), 40)


def test_flow_is_refused_without_a_reported_program():
    for manual in ({}, {"Manual": bytes(62)}):
        with pytest.raises(ServiceValidationError, match="not reported its water movement"):
            write("pump_a_speed", {"Mode": 0, **manual}, 40)


def test_new_pattern_starts_from_the_defaults_of_the_app():
    # ChangePumpModeDialog.java:560-603: +50 %, ramps 10 s, holds 4 s, -50 %
    assert write("pump_a_pattern", flow(), "Alternating") == {
        "Manual": pad("0c" "0301054a4a00054444" "000003", 62)
    }
    # :192-205
    assert write("pump_b_pattern", flow(ALTERNATING), "Timed delay") == {
        "Manual": pad("0e0301084a4a00064481" "0701050005", 62)
    }


def test_new_pattern_of_pump_a_ends_the_link():
    # ChangePumpModeDialog.java:180-185, 216-223, 604-606
    assert write("pump_a_pattern", flow(ALTERNATING), "Pulsing") == {
        "Manual": pad("07" "01010544" "000105", 62)
    }


def test_choosing_the_current_pattern_changes_nothing():
    assert write("pump_a_pattern", flow(ALTERNATING), "Alternating") == {
        "Manual": pad(ALTERNATING, 62)
    }


def test_link_the_app_does_not_offer_is_refused():
    with pytest.raises(ServiceValidationError, match="Pump B cannot use Reversed timed delay"):
        write("pump_b_pattern", flow(ALTERNATING), "Reversed timed delay")
    assert "Synchronized" not in ENTITIES["pump_a_pattern"].options
    assert "Synchronized" in ENTITIES["pump_b_pattern"].options


def test_program_is_not_edited_between_two_modes():
    # DashBoardFragment.java:492-500; the run mode switch still works there
    with pytest.raises(ServiceValidationError, match="run mode"):
        write("pump_a_speed", flow(Mode=5), 40)
    assert write("run_mode", {"Mode": 5}, "User program") == {"Mode": 1}


# -- Actions -----------------------------------------------------------

PUMP_A = {
    "pattern": "Alternating", "speed": 80, "min_speed": -60,
    "ramp_up": 10, "ramp_down": 10, "hold_high": 4, "hold_low": 60,
}
PUMP_B = {"pattern": "Synchronized", "speed": 70, "min_speed": -40}


def test_set_flow_sends_the_mode_first():
    # PumpEditActivity.java:1291-1297
    program = {"Manual": pad(ALTERNATING, 62)}
    attrs = {"Mode": 1}
    assert act("set_gyre_flow", attrs, pump_a=PUMP_A, pump_b=PUMP_B) == [{"Mode": 0}, program]
    assert act("set_gyre_flow", attrs, pump_a=PUMP_A, pump_b=PUMP_B, activate=False) == [program]


@pytest.mark.parametrize("change", [
    {"pulse_time": 1}, {"ramp_up": 3}, {"hold_low": 90}, {"min_speed": 80}, {"speed": 85},
])
def test_set_flow_refuses_values_the_app_does_not_offer(change):
    with pytest.raises(ServiceValidationError):
        act("set_gyre_flow", {"Mode": 0}, pump_a={**PUMP_A, **change}, pump_b=PUMP_B)


def test_set_schedule_sorts_and_numbers_from_one():
    # PumpAutoFragment.java:536-549, PumpEditActivity.java:1281-1289
    points = [
        {
            "time": "20:30",
            "pump_a": {"pattern": "Alternating", "speed": 50},
            "pump_b": {"pattern": "Synchronized", "speed": 50},
        },
        {
            "time": "08:00",
            "pump_a": {"pattern": "Pulsing", "speed": 60, "pulse_time": 0.6},
            "pump_b": {"pattern": "Anti-synchronized", "speed": 60},
        },
    ]
    with patch(
        "custom_components.maxspect.devices.gyre.dt_util.now",
        return_value=datetime(2027, 1, 3, 0, 30),
    ):
        changes = act("set_gyre_schedule", {"Mode": 0}, points=points)
    program = {"Auto": pad(
        "1c02" "010800" "01010606" "060106" "02141e" "0301054a4a00054444" "0501050005", 781
    )}
    assert changes == [{"Time": bytes.fromhex("001b0103001e00")}, {"Mode": 1}, program]
    assert act(
        "set_gyre_schedule", {"Mode": 0}, points=points, activate=False, sync_clock=False,
    ) == [program]


def test_set_schedule_preset_is_numbered_like_a_saved_schedule():
    # ParseCoolDataUtil.java:577-1018 (position 4), numbers as in PumpAutoFragment.java:543-549
    assert act("set_gyre_schedule", {"Mode": 1}, preset=5, sync_clock=False) == [
        {"Mode": 1},
        {"Auto": pad(
            "2604" "010000040103060103" "020600040105060105"
            "030a000101084a060108" "041200040105060105", 781
        )},
    ]


def test_set_schedule_refuses_bad_points():
    pump = {"pattern": "Constant speed", "speed": 50}

    def points(*times):
        return [{"time": time, "pump_a": pump, "pump_b": pump} for time in times]

    for data in (
        {}, {"points": []}, {"points": points("08:00"), "preset": 1}, {"points": points("08:15")},
        {"points": points("08:00", "08:00")},
        {"points": points(*(f"{hour:02}:00" for hour in range(13)))},
    ):
        with pytest.raises(ServiceValidationError):
            act("set_gyre_schedule", {"Mode": 1}, **data)
    with pytest.raises(vol.Invalid):
        act("set_gyre_schedule", {"Mode": 1}, preset=6)
