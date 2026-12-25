"""The infrared messages of a Panasonic heat pump's remote.

Every message is two frames: a header that never changes, and the message itself, which ends in a checksum. A state
message carries everything the remote's display shows, so there is no message for, say, one degree warmer. Powerful and
quiet are short messages of their own, which only toggle.

The heat pumps' series share the places of the settings and differ in a few bytes around them. A Format holds those.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

from homeassistant.components.infrared import InfraredCommand

MIN_TEMPERATURE = 16
MAX_TEMPERATURE = 30

CARRIER_HZ = 36700
# Durations in microseconds. A bit is a pulse and a gap, and the gap's length tells a one from a zero.
LEADER = (3456, -1728)
PULSE = 432
ZERO_GAP = -432
ONE_GAP = -1296
FRAME_GAP = -10000

HEADER = bytes.fromhex("0220e00400000006")
PREFIX = bytes.fromhex("0220e004")
STATE_LENGTH = 19
TOGGLE_LENGTH = 8

ON_TIMER = 0x02
OFF_TIMER = 0x04
# What a timer that isn't set has as its time, which otherwise is in minutes from midnight.
NO_TIME = 0x600


class Mode(IntEnum):
    """What the heat pump does when it is on."""

    AUTO = 0
    DRY = 2
    COOL = 3
    HEAT = 4


class Fan(IntEnum):
    """The fan speed."""

    LOW = 3
    MEDIUM_LOW = 4
    MEDIUM = 5
    MEDIUM_HIGH = 6
    HIGH = 7
    AUTO = 10


class Vertical(IntEnum):
    """Where the horizontal louver points, up or down."""

    HIGHEST = 1
    HIGH = 2
    MIDDLE = 3
    LOW = 4
    LOWEST = 5
    AUTO = 15


class Horizontal(IntEnum):
    """Where the vertical vanes point, left or right."""

    MIDDLE = 6
    FAR_LEFT = 9
    LEFT = 10
    RIGHT = 11
    FAR_RIGHT = 12
    AUTO = 13


@dataclass(frozen=True, kw_only=True)
class AcState:
    """Everything a state message carries. The mode is kept while the power is off, as the remote does."""

    power: bool = False
    mode: Mode = Mode.AUTO
    temperature: int = 21
    fan: Fan = Fan.AUTO
    vertical: Vertical = Vertical.AUTO
    horizontal: Horizontal = Horizontal.AUTO

    def message(self, message_format: Format) -> bytes:
        """The state as the remote sends it."""
        message = bytearray(message_format.template)
        message[5] |= self.mode << 4 | self.power
        message[6] = self.temperature * 2
        message[8] = self.fan << 4 | self.vertical
        if message_format.sideways:
            message[9] = self.horizontal
        return _with_checksum(bytes(message))


def _with_checksum(message: bytes) -> bytes:
    return message + bytes([sum(message) & 0xFF])


POWERFUL = _with_checksum(PREFIX + bytes.fromhex("808635"))
QUIET = _with_checksum(PREFIX + bytes.fromhex("808133"))


@dataclass(frozen=True, kw_only=True)
class Format:
    """What is particular to a series: a state message without its settings and checksum, and what the remote has."""

    template: bytes
    sideways: bool = True
    powerful: bytes | None = POWERFUL
    quiet: bytes | None = QUIET


def template_of(message: bytes, sideways: bool) -> bytes:
    """A state message with its settings taken out."""
    template = bytearray(message[:-1])
    template[5] &= 0x0E
    template[6] = template[8] = 0
    if sideways:
        template[9] = 0
    return bytes(template)


def has_timer(message: bytes) -> bool:
    """Whether a state message sets a timer. Some remotes always send the timers' bits, so a time is needed too."""
    on = int.from_bytes(message[10:12], "little") & 0x7FF
    off = int.from_bytes(message[11:13], "little") >> 4 & 0x7FF
    return bool((message[5] & ON_TIMER and on != NO_TIME) or (message[5] & OFF_TIMER and off != NO_TIME))


def _format(template: str, sideways: bool) -> Format:
    return Format(template=PREFIX + bytes.fromhex(template), sideways=sideways)


# EKE is captured from its remote. The rest are from the infrared-protocols library, which Home Assistant uses. Its CKP
# is left out, as its messages toggle the power, so nothing would be sure to turn the heat pump off.
FORMATS = {
    "dke": _format("0000008000" + "00" + "000ee00000010006", sideways=True),
    "eke": _format("0008008000" + "00" + "000ee00000810006", sideways=True),
    "jke": _format("0000008000" + "00" + "000ee00000810000", sideways=False),
    "lke": _format("0002008000" + "06" + "000ee00000810000", sideways=False),
    "nke": _format("0000008000" + "06" + "000ee00000810000", sideways=False),
    "pke": _format("0008008000" + "00" + "000ee00000810000", sideways=False),
    "rkr": _format("0008008000" + "00" + "000ee00000890000", sideways=True),
}


def recognise(message: bytes) -> str | None:
    """The known format a state message is in."""
    return next((key for key, known in FORMATS.items() if template_of(message, known.sideways) == known.template), None)


class PanasonicCommand(InfraredCommand):
    """A message as pulses and gaps, for any infrared emitter."""

    def __init__(self, message: bytes) -> None:
        """Take a message with its checksum."""
        super().__init__(modulation=CARRIER_HZ)
        self.message = message

    def get_raw_timings(self) -> list[int]:
        """The pulses as positive and the gaps as negative microseconds."""
        return [*_frame(HEADER), FRAME_GAP, *_frame(self.message)]


def _frame(data: bytes) -> list[int]:
    timings = [*LEADER]
    for byte in data:
        for bit in range(8):
            timings += (PULSE, ONE_GAP if byte >> bit & 1 else ZERO_GAP)
    return [*timings, PULSE]


def decode(timings: list[int]) -> list[bytes]:
    """The frames in received pulses and gaps. The signs are ignored, as not every receiver gives them."""
    frames: list[list[bool]] = []
    for pulse, gap in zip(timings[::2], timings[1::2], strict=False):
        if abs(pulse) > LEADER[0] * 0.7:
            frames.append([])
        elif frames and abs(gap) < -FRAME_GAP / 2:
            frames[-1].append(abs(gap) > (PULSE - ONE_GAP) / 2)
    return [_bytes(bits) for bits in frames if bits and len(bits) % 8 == 0]


def _bytes(bits: list[bool]) -> bytes:
    return bytes(sum(bit << i for i, bit in enumerate(bits[n : n + 8])) for n in range(0, len(bits), 8))


def is_message(frame: bytes) -> bool:
    """Whether a frame is a state or a toggle of these remotes, received whole."""
    return len(frame) in (STATE_LENGTH, TOGGLE_LENGTH) and frame != HEADER and frame[:4] == PREFIX and _with_checksum(frame[:-1]) == frame
