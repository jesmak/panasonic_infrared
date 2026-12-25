"""Learning a format from presses, with the messages of a CS-E9EKEB's remote, A75C2807."""

from __future__ import annotations

import pytest

from custom_components.panasonic_infrared.const import CONF_FORMAT, CONF_TAUGHT, TAUGHT
from custom_components.panasonic_infrared.protocol import (
    FORMATS,
    POWERFUL,
    QUIET,
    AcState,
    Fan,
    Format,
    Horizontal,
    Mode,
    PanasonicCommand,
    Vertical,
)
from custom_components.panasonic_infrared.teaching import Recognising, Teaching, entry_format

# What the remote sends when it is taught: 20 degrees, 21 degrees, fan, flap, sideways, Powerful, Quiet, mode and off.
PRESSES = [
    "0220e00400492880af0d000ee0000081000628",
    "0220e00400492a80af0d000ee000008100062a",
    "0220e00400492a803f0d000ee00000810006ba",
    "0220e00400492a80310d000ee00000810006ac",
    "0220e00400492a803106000ee00000810006a5",
    POWERFUL.hex(),
    QUIET.hex(),
    "0220e00400392e807106000ee00000810006d9",
    "0220e00400382e807106000ee00000810006d8",
]

# A made-up format, with a byte no known one has.
UNKNOWN = AcState(power=True, mode=Mode.HEAT).message(Format(template=bytes.fromhex("0220e004000400800000000ee00000810006"))).hex()


def timings(message: str) -> list[int]:
    return PanasonicCommand(bytes.fromhex(message)).get_raw_timings()


def with_timer(message: str) -> str:
    """A state message with an on timer at 16.10."""
    timed = bytearray.fromhex(message)[:-1]
    timed[5] |= 0x02
    timed[10:12] = bytes.fromhex("ca0b")
    return (timed + bytes([sum(timed) & 0xFF])).hex()


def teaching(**has: bool) -> Teaching:
    return Teaching(**{"sideways": True, "powerful": True, "quiet": True, **has})


def taught_format(taught: Teaching) -> object:
    return entry_format({CONF_FORMAT: TAUGHT, CONF_TAUGHT: taught.result()})


@pytest.mark.parametrize("key", FORMATS)
def test_recognises_every_known_format(key: str) -> None:
    state = AcState(power=False, mode=Mode.DRY, temperature=17, fan=Fan.HIGH, vertical=Vertical.LOW, horizontal=Horizontal.MIDDLE)
    recognising = Recognising()
    assert recognising.take(timings(state.message(FORMATS[key]).hex())) is None
    assert (recognising.press, recognising.message_format) == (None, key)


def test_does_not_recognise_a_toggle_or_an_unknown_format() -> None:
    recognising = Recognising()
    assert recognising.take(timings(POWERFUL.hex())) == "no_settings"
    assert recognising.take(timings(UNKNOWN)) == "unknown_format"
    assert recognising.press == "recognise"


def test_learns_the_format_of_the_tested_remote() -> None:
    taught = teaching()
    assert [taught.take(timings(message)) for message in PRESSES] == [None] * 9
    assert taught.press is None
    assert taught_format(taught) == FORMATS["eke"]
    assert [line.split()[-1] for line in taught.messages] == PRESSES


def test_learns_a_format_without_sideways_or_toggles() -> None:
    nke = FORMATS["nke"]
    taught = teaching(sideways=False, powerful=False, quiet=False)
    states = [
        AcState(power=True, mode=Mode.HEAT, temperature=20),
        AcState(power=True, mode=Mode.HEAT, temperature=21),
        AcState(power=True, mode=Mode.HEAT, temperature=21, fan=Fan.LOW),
        AcState(power=True, mode=Mode.HEAT, temperature=21, fan=Fan.LOW, vertical=Vertical.HIGHEST),
        AcState(power=True, mode=Mode.COOL, temperature=25),
        AcState(power=False, mode=Mode.COOL, temperature=25),
    ]
    assert [taught.take(timings(state.message(nke).hex())) for state in states] == [None] * 6
    assert taught.press is None
    learned = taught_format(taught)
    assert (learned.template, learned.sideways, learned.powerful, learned.quiet) == (nke.template, False, None, None)


def test_a_held_button_is_not_the_next_press() -> None:
    taught = teaching()
    taught.take(timings(PRESSES[0]))
    assert taught.take(timings(PRESSES[0])) is None
    assert taught.press == "temperature"


def test_a_wrong_press_can_be_followed_by_the_right_one() -> None:
    taught = teaching()
    taught.take(timings(PRESSES[0]))
    # The fan instead of the temperature, and then the temperature with the fan still changed.
    heat = {"power": True, "mode": Mode.HEAT, "fan": Fan.LOW}
    assert taught.take(timings(AcState(**heat, temperature=20).message(FORMATS["eke"]).hex())) == "wrong_press"
    assert taught.press == "temperature"
    assert taught.take(timings(AcState(**heat, temperature=21).message(FORMATS["eke"]).hex())) is None
    assert taught.press == "fan"


def test_starts_only_from_the_asked_settings() -> None:
    taught = teaching()
    assert taught.take(timings(PRESSES[1])) == "wrong_start"
    assert taught.press == "start"


def test_a_remote_that_only_toggles_the_power_is_not_learned() -> None:
    """Its message is the same whether it turns the heat pump on or off, so nothing changes in the last press."""
    taught = teaching(powerful=False, quiet=False)
    for message in (*PRESSES[:5], PRESSES[7], PRESSES[7]):
        assert taught.take(timings(message)) is None
    assert taught.press == "off"
    # The mode pressed once more instead, still without the power changing.
    other = AcState(power=True, mode=Mode.COOL, temperature=23).message(FORMATS["eke"])
    assert taught.take(timings(other.hex())) == "wrong_press"
    assert taught.press == "off"


def test_a_remote_without_sideways_vanes_does_not_start_with_them_chosen() -> None:
    message = AcState(power=True, mode=Mode.HEAT, temperature=20).message(FORMATS["jke"]).hex()
    assert teaching().take(timings(message)) == "wrong_start"
    assert teaching(sideways=False).take(timings(message)) is None


@pytest.mark.parametrize(
    "received",
    [
        # A broken checksum, another remote's message and noise.
        timings("0220e00400492880af0d000ee0000081000629"),
        timings("aabbccdd"),
        [500, -500] * 40,
    ],
)
def test_tells_when_the_message_is_not_known(received: list[int]) -> None:
    taught = teaching()
    assert taught.take(received) == "not_supported"
    assert taught.messages[0].startswith("start: ")


def test_a_remote_with_a_timer_on_is_not_learned() -> None:
    """Its time would otherwise be sent with every message."""
    for presses in (Recognising(), teaching()):
        assert presses.take(timings(with_timer(PRESSES[0]))) == "timer_on"
        assert presses.take(timings(PRESSES[0])) is None


def test_the_other_toggle_is_the_wrong_press() -> None:
    taught = teaching()
    for message in PRESSES[:5]:
        taught.take(timings(message))
    assert taught.take(timings(QUIET.hex())) == "wrong_press"
    assert taught.take(timings(POWERFUL.hex())) is None
    # Let go and pressed again, after something else came in between.
    assert taught.take(timings(PRESSES[4])) == "not_separate"
    assert taught.take(timings(POWERFUL.hex())) == "wrong_press"
    assert taught.take(timings(QUIET.hex())) is None
    learned = taught_format(taught)
    assert (learned.powerful, learned.quiet) == (POWERFUL, QUIET)


def test_the_mode_press_has_to_change_the_mode() -> None:
    taught = teaching(powerful=False, quiet=False)
    for message in PRESSES[:5]:
        taught.take(timings(message))
    # The temperature, which a new mode may bring along but not alone.
    warmer = AcState(power=True, mode=Mode.HEAT, temperature=22, fan=Fan.LOW, vertical=Vertical.HIGHEST, horizontal=Horizontal.MIDDLE)
    assert taught.take(timings(warmer.message(FORMATS["eke"]).hex())) == "wrong_press"
    assert taught.press == "mode"


def test_the_rest_of_the_message_stays_the_same() -> None:
    taught = teaching()
    taught.take(timings(PRESSES[0]))
    # The right press, but in another format.
    other = AcState(power=True, mode=Mode.HEAT, temperature=21).message(FORMATS["dke"])
    assert taught.take(timings(other.hex())) == "not_supported"
    assert taught.press == "temperature"


@pytest.mark.parametrize(("presses", "byte", "value"), [(2, 8, 0x8F), (3, 8, 0x36), (4, 9, 0x07)])
def test_an_unknown_speed_or_direction_is_not_learned(presses: int, byte: int, value: int) -> None:
    taught = teaching()
    for message in PRESSES[:presses]:
        taught.take(timings(message))
    unknown = bytearray.fromhex(PRESSES[presses - 1])[:-1]
    unknown[byte] = value
    assert taught.take(timings((unknown + bytes([sum(unknown) & 0xFF])).hex())) == "not_supported"
    assert taught.press == ("fan", "flap", "sideways")[presses - 2]


def test_a_toggle_that_is_not_separate_can_be_skipped() -> None:
    taught = teaching()
    for message in PRESSES[:5]:
        taught.take(timings(message))
    assert taught.take(timings(PRESSES[3])) == "not_separate"
    taught.skip()
    assert taught.press == "quiet"
    for message in PRESSES[6:]:
        assert taught.take(timings(message)) is None
    assert taught_format(taught).powerful is None
