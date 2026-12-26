"""Decode and encode Gyre program settings using the Syna-G field layout."""

PATTERNS = {
    0: "Constant speed", 1: "Pulsing", 2: "Gradual pulsing", 3: "Alternating",
    4: "Random", 5: "Synchronized", 6: "Anti-synchronized",
    7: "Timed delay", 8: "Reversed timed delay",
}

# Pump A's pattern: the ways pump B can be linked to it.
LINKS = {0: (), 1: (5, 6, 7), 2: (5, 6, 7, 8), 3: (5, 6, 7), 4: (5, 6)}

# Links the app reads but does not offer. They are shown, not written.
_READABLE_LINKS = {**LINKS, 0: (5, 6), 1: (5, 6, 7, 8)}

MAX_ENTRIES = 12
PROGRAM_LENGTHS = {False: 62, True: 781}  # by "scheduled"

_RAMPS = (2, 4, 6, 8, 10, 15, 20, 30, 40, 60)
_PULSES = (0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.5, 2, 4, 6, 10)
_HOLDS = (2, 4, 6, 8, 10, 15, 20, 30, 40, 60, 120, 300, 600, 1800, 3600, 14400, 28800)


def _seconds(value: int) -> float:
    """Two bits of unit (0.1 s, second, minute, hour), six bits of number."""
    unit, number = value >> 6, value & 63
    return number * (1, 60, 3600)[unit - 1] if unit else number / 10


# Several bytes can mean the same time. The app uses the largest unit: the last one here.
_TIME_BYTES = {_seconds(value): value for value in range(256)}


def decode_program(value: object, *, scheduled: bool) -> list[dict]:
    """Return complete entries; reject incomplete or unsupported layouts."""
    if not isinstance(value, (str, bytes)):
        return []
    try:
        data = bytes.fromhex(value) if isinstance(value, str) else value
        end = data[0] + 1
        if end > len(data):
            return []
        data = data[:end]
        count, offset = (data[1], 2) if scheduled else (1, 1)
        entries = []
        for _ in range(count):
            entry = {}
            if scheduled:
                number, hour, minute = data[offset:offset + 3]
                if hour > 23 or minute > 59:
                    return []
                entry.update(number=number, time=f"{hour:02}:{minute:02}", minute=hour * 60 + minute)
                offset += 3
            a_pattern = data[offset]
            for channel in ("a", "b"):
                pattern = data[offset]
                if pattern not in LINKS and (channel == "a" or pattern not in _READABLE_LINKS[a_pattern]):
                    return []
                length = {0: 3, 1: 4, 2: 4, 3: 9, 4: 3}.get(pattern, 5 if a_pattern == 3 else 3)
                if offset + length > len(data):
                    return []
                block = data[offset:offset + length]
                direction, speed = block[1:3]
                if direction not in (0, 1) or speed > 10:
                    return []
                settings = {
                    "pattern": PATTERNS[pattern], "pattern_code": pattern,
                    "power_percent": speed * 10,
                    "direction": "Forward" if direction else "Reverse",
                    "signed_power_percent": speed * 10 * (1 if direction else -1),
                    "raw_hex": block.hex(),
                }
                if pattern == 3 or length == 5:
                    low_direction, low_speed = block[5:7] if pattern == 3 else block[3:5]
                    if low_direction not in (0, 1) or low_speed > 10:
                        return []
                    settings["alternate_power_percent"] = low = low_speed * 10 * (1 if low_direction else -1)
                    if low >= settings["signed_power_percent"]:
                        settings["problem"] = "The speed is not above the lowest speed. Set this pattern again."
                if pattern in (1, 2):
                    settings["pulse_time"] = _seconds(block[3])
                elif pattern == 3:
                    settings.update(
                        ramp_up=_seconds(block[3]), ramp_down=_seconds(block[4]),
                        hold_high=_seconds(block[7]), hold_low=_seconds(block[8]),
                    )
                entry[channel] = settings
                offset += length
            entries.append(entry)
        # Some firmware includes one trailing zero in the declared manual length.
        if any(data[offset:]):
            return []
        return entries
    except (ValueError, IndexError, TypeError):
        return []


def _encode_speed(percent: float) -> bytes:
    return bytes([percent > 0, abs(int(percent)) // 10])


def _encode_pump(name: str, pump: dict, a_pattern: int) -> bytes:
    pattern, speed = pump["pattern_code"], pump["signed_power_percent"]
    label = f"{name} ({PATTERNS[pattern]})"

    def time(key: str, allowed: tuple[float, ...]) -> int:
        if pump[key] not in allowed:
            raise ValueError(
                f"{label}: {key} must be one of {', '.join(map(str, allowed))} seconds."
            )
        return _TIME_BYTES[pump[key]]

    alternating = pattern == 3 or (pattern > 4 and a_pattern == 3)
    if speed not in range(-90 if alternating else -100, 101, 10):
        raise ValueError(
            f"{label}: the speed must be {-90 if alternating else -100} to 100 % in steps of 10."
        )
    if pattern != 0 and not alternating and abs(speed) < 20:
        raise ValueError(f"{label}: the speed must be at least 20 % forward or reverse.")
    block = bytes([pattern]) + _encode_speed(speed)
    if pattern in (1, 2):
        block += bytes([time("pulse_time", _PULSES)])
    if pattern == 3:
        block += bytes([time("ramp_up", _RAMPS), time("ramp_down", _RAMPS)])
    if alternating:
        low = pump["alternate_power_percent"]
        if low not in range(-100, int(speed), 10):
            raise ValueError(
                f"{label}: the lowest speed must be -100 % or more, in steps of 10, and below the speed."
            )
        block += _encode_speed(low)
    if pattern == 3:
        block += bytes([time("hold_high", _HOLDS), time("hold_low", _HOLDS)])
    return block


def encode_program(entries: list[dict], *, scheduled: bool) -> bytes:
    """The full-length value for entries as decode_program returns them.

    Raises ValueError with a text for the user when the app could not write this program.
    """
    body = b""
    if scheduled:
        if not 1 <= len(entries) <= MAX_ENTRIES:
            raise ValueError(f"Give 1 to {MAX_ENTRIES} time points.")
        if len({entry["minute"] for entry in entries}) != len(entries):
            raise ValueError("Two time points have the same time. Give each one its own time.")
        body = bytes([len(entries)])
    for entry in entries:
        if scheduled:
            if entry["minute"] not in range(0, 24 * 60, 30):
                raise ValueError("Time points must be on the hour or the half hour.")
            body += bytes([entry["number"], *divmod(entry["minute"], 60)])
        a_pattern, b_pattern = entry["a"]["pattern_code"], entry["b"]["pattern_code"]
        if a_pattern not in LINKS:
            raise ValueError(f"Pump A cannot use {PATTERNS[a_pattern]}. Only pump B can be linked.")
        if b_pattern not in LINKS and b_pattern not in LINKS[a_pattern]:
            raise ValueError(
                f"Pump B cannot use {PATTERNS[b_pattern]} while pump A uses {PATTERNS[a_pattern]}."
            )
        body += _encode_pump("Pump A", entry["a"], a_pattern)
        body += _encode_pump("Pump B", entry["b"], a_pattern)
    return (bytes([len(body)]) + body).ljust(PROGRAM_LENGTHS[scheduled], b"\0")


def active_entry(entries: list[dict], minute: int) -> dict | None:
    """Select a daily schedule entry, including the midnight wrap."""
    if not entries:
        return None
    entries = sorted(entries, key=lambda entry: entry["minute"])
    return next((entry for entry in reversed(entries) if entry["minute"] <= minute), entries[-1])


def decode_serial_number(value: object) -> str | None:
    """Decode a nonempty printable ASCII serial from the reported bytes."""
    if not isinstance(value, str):
        return None
    try:
        serial = bytes.fromhex(value).rstrip(b"\x00").decode("ascii")
    except (ValueError, UnicodeDecodeError):
        return None
    return serial if serial and serial.isprintable() else None
