"""Finding out a remote's message format from its presses.

Every state message carries all the settings, so one press is enough to recognise a known format. An unknown one is
learned from a few more, which check that each setting is where it is expected to be, as each press may change only its
own.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .const import CONF_FORMAT, CONF_TAUGHT, TAUGHT
from .protocol import (
    FORMATS,
    STATE_LENGTH,
    TOGGLE_LENGTH,
    AcState,
    Fan,
    Format,
    Horizontal,
    Mode,
    Vertical,
    decode,
    has_timer,
    is_message,
    recognise,
    template_of,
)
from .protocol import POWERFUL as POWERFUL_MESSAGE
from .protocol import QUIET as QUIET_MESSAGE

RECOGNISE = "recognise"
START = "start"
TEMPERATURE = "temperature"
FAN = "fan"
FLAP = "flap"
SIDEWAYS = "sideways"
POWERFUL = "powerful"
QUIET = "quiet"
MODE = "mode"
OFF = "off"
TOGGLES = (POWERFUL, QUIET)
# The message of the other button, which is the wrong one for each.
OTHER_TOGGLE = {POWERFUL: QUIET_MESSAGE, QUIET: POWERFUL_MESSAGE}

START_STATE = AcState(power=True, mode=Mode.HEAT, temperature=20)

# What each press changes, by the names in _settings. A remote may remember the settings of each mode, so a new mode
# may bring any of them along.
CHANGES = {
    TEMPERATURE: {"temperature"},
    FAN: {"fan"},
    FLAP: {"vertical"},
    SIDEWAYS: {"horizontal"},
    MODE: {"mode", "temperature", "fan", "vertical", "horizontal"},
    OFF: {"power"},
}
KNOWN = {FAN: ("fan", Fan), FLAP: ("vertical", Vertical), SIDEWAYS: ("horizontal", Horizontal)}


def entry_format(data: Mapping[str, Any]) -> Format:
    """The format a heat pump's settings choose."""
    if data[CONF_FORMAT] != TAUGHT:
        return FORMATS[data[CONF_FORMAT]]
    taught = data[CONF_TAUGHT]
    return Format(
        template=bytes.fromhex(taught["template"]),
        sideways=taught[SIDEWAYS],
        powerful=bytes.fromhex(taught[POWERFUL]) if taught[POWERFUL] else None,
        quiet=bytes.fromhex(taught[QUIET]) if taught[QUIET] else None,
    )


def _settings(message: bytes) -> dict[str, int]:
    return {
        "power": message[5] & 1,
        "mode": message[5] >> 4,
        "temperature": message[6],
        "fan": message[8] >> 4,
        "vertical": message[8] & 0x0F,
        "horizontal": message[9],
    }


def report(message_format: str, messages: list[str]) -> str:
    """The format and everything that was received, for sharing."""
    return "\n".join([f"format: {message_format}", *messages])


class Presses:
    """The presses to ask for, and what has come of them."""

    def __init__(self, presses: list[str]) -> None:
        """Take the presses in their order."""
        self.presses = presses
        self.messages: list[str] = []
        self._next = 0
        self._last = b""

    @property
    def press(self) -> str | None:
        """The press to ask for, or none when all are done."""
        return self.presses[self._next] if self._next < len(self.presses) else None

    @property
    def number(self) -> int:
        """The press's number, from one."""
        return self._next + 1

    def skip(self) -> None:
        """Leave out the press, as the remote has no such message."""
        self._next += 1

    def take(self, timings: list[int]) -> str | None:
        """Take what was received, and tell what was wrong with it, if anything."""
        frames = decode(timings)
        message = frames[-1] if frames else b""
        if message and message == self._last:
            # The previous press again, such as a button held for long.
            return None
        if not is_message(message):
            problem = "not_supported"
        elif len(message) == STATE_LENGTH and has_timer(message):
            # Its time would become a part of the format and be sent with every message.
            problem = "timer_on"
        else:
            problem = self._check(message)
        # After a problem the same message is looked at again, so that it is told about again.
        self._last = b"" if problem else message
        received = " ".join(frame.hex() for frame in frames) or ",".join(str(timing) for timing in timings)
        self.messages.append(f"{self.press}: {received}" + (f" ({problem})" if problem else ""))
        if not problem:
            self._next += 1
        return problem

    def _check(self, message: bytes) -> str | None:
        raise NotImplementedError


class Recognising(Presses):
    """One press, to find the format among the known ones."""

    message_format: str | None = None

    def __init__(self) -> None:
        """Ask for any press that sends the settings."""
        super().__init__([RECOGNISE])

    def _check(self, message: bytes) -> str | None:
        if len(message) != STATE_LENGTH:
            return "no_settings"
        self.message_format = recognise(message)
        return None if self.message_format else "unknown_format"


class Teaching(Presses):
    """The presses an unknown format is learned from."""

    def __init__(self, sideways: bool, powerful: bool, quiet: bool) -> None:
        """Choose the presses by what the remote has."""
        self._sideways = sideways
        asked = {SIDEWAYS: sideways, POWERFUL: powerful, QUIET: quiet}
        # The mode comes late, as it may change the other settings.
        order = (START, TEMPERATURE, FAN, FLAP, SIDEWAYS, POWERFUL, QUIET, MODE, OFF)
        super().__init__([press for press in order if asked.get(press, True)])
        self._toggles: dict[str, bytes] = {}
        self._template = b""
        self._state = b""

    def _check(self, message: bytes) -> str | None:
        press = self.press
        if press in TOGGLES:
            if len(message) != TOGGLE_LENGTH:
                return "not_separate"
            if message == OTHER_TOGGLE[press]:
                return "wrong_press"
            self._toggles[press] = message
            return None
        if len(message) != STATE_LENGTH:
            return "wrong_press"
        if press == START:
            template = template_of(message, self._sideways)
            if START_STATE.message(Format(template=template, sideways=self._sideways)) != message:
                return "wrong_start"
            self._template = template
            self._state = message
            return None
        if template_of(message, self._sideways) != self._template:
            return "not_supported"
        before, after = _settings(self._state), _settings(message)
        # Kept even when it was the wrong press, as the remote's settings have changed all the same.
        self._state = message
        changed = {name for name, value in after.items() if value != before[name]}
        if not changed or not changed <= CHANGES[press] or (press == MODE and "mode" not in changed):
            return "wrong_press"
        if press in KNOWN:
            name, values = KNOWN[press]
            if after[name] not in values:
                return "not_supported"
        return None

    def result(self) -> dict[str, Any]:
        """The format as the settings store it."""
        return {
            "template": self._template.hex(),
            SIDEWAYS: self._sideways,
            POWERFUL: self._toggles[POWERFUL].hex() if POWERFUL in self._toggles else None,
            QUIET: self._toggles[QUIET].hex() if QUIET in self._toggles else None,
            "messages": self.messages,
        }
