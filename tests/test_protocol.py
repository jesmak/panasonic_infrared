"""The messages against ones captured from a CS-E9EKEB's remote, A75C2807."""

from __future__ import annotations

import pytest
from infrared_protocols.commands.panasonic_ac import (
    PanasonicAcCommand,
    PanasonicAcFanSpeed,
    PanasonicAcMode,
    PanasonicAcModel,
    PanasonicAcSwingAxis1,
    PanasonicAcSwingAxis2,
)

from custom_components.panasonic_infrared.protocol import (
    FORMATS,
    HEADER,
    POWERFUL,
    QUIET,
    AcState,
    Fan,
    Horizontal,
    Mode,
    PanasonicCommand,
    Vertical,
    decode,
    has_timer,
)

HEAT = {"power": True, "mode": Mode.HEAT}
COOL = {"mode": Mode.COOL, "temperature": 23, "fan": Fan.HIGH, "vertical": Vertical.HIGHEST, "horizontal": Horizontal.MIDDLE}


@pytest.mark.parametrize(
    ("state", "captured"),
    [
        (AcState(**HEAT, temperature=20), "0220e00400492880af0d000ee0000081000628"),
        (AcState(**HEAT, temperature=21), "0220e00400492a80af0d000ee000008100062a"),
        (AcState(**HEAT, temperature=21, fan=Fan.LOW), "0220e00400492a803f0d000ee00000810006ba"),
        (AcState(**HEAT, temperature=21, fan=Fan.LOW, vertical=Vertical.HIGHEST), "0220e00400492a80310d000ee00000810006ac"),
        (
            AcState(**HEAT, temperature=21, fan=Fan.LOW, vertical=Vertical.HIGHEST, horizontal=Horizontal.MIDDLE),
            "0220e00400492a803106000ee00000810006a5",
        ),
        (AcState(power=True, **COOL), "0220e00400392e807106000ee00000810006d9"),
        (AcState(power=False, **COOL), "0220e00400382e807106000ee00000810006d8"),
    ],
)
def test_state_messages_match_the_remote(state: AcState, captured: str) -> None:
    assert state.message(FORMATS["eke"]).hex() == captured


def test_toggles_match_the_remote() -> None:
    assert POWERFUL.hex() == "0220e00480863541"
    assert QUIET.hex() == "0220e0048081333a"


@pytest.mark.parametrize(
    ("message", "timer"),
    [
        # On at 16.10 and off at 6.30 from a CKP remote, and made from it, only the one and only the other.
        ("0220e004004e2e80af00ca6b981000014804db", True),
        ("0220e004004a2e80af00ca03601000014804", True),
        ("0220e004004c2e80af000066981000014804", True),
        # Remotes that send both timers' bits without a timer, from the DKE and CKP series.
        ("0220e004004f3280af0d000660000001000630", False),
        ("0220e004004e2e80af00000ee01100010006b7", False),
        # The tested remote.
        ("0220e00400492880af0d000ee0000081000628", False),
    ],
)
def test_a_timer_is_told_by_its_time(message: str, timer: bool) -> None:
    assert has_timer(bytes.fromhex(message)) is timer


def test_timings_carry_the_header_and_the_message() -> None:
    timings = PanasonicCommand(QUIET).get_raw_timings()

    # A receiver sees pulses and gaps in turn, from the first pulse to the last.
    assert all((timing > 0) == (index % 2 == 0) for index, timing in enumerate(timings))
    assert len(timings) % 2 == 1

    assert decode(timings) == [HEADER, QUIET]


def test_presets_match_home_assistants_library() -> None:
    for series in ("DKE", "JKE", "LKE", "NKE", "PKE", "RKR"):
        message_format = FORMATS[series.lower()]
        library = PanasonicAcCommand(
            model=PanasonicAcModel(series),
            mode=PanasonicAcMode.COOL,
            temperature=23,
            fan=PanasonicAcFanSpeed.LOW,
            swing_axis1=PanasonicAcSwingAxis1.HIGHEST,
            swing_axis2=PanasonicAcSwingAxis2.FULL_LEFT if message_format.sideways else None,
        )
        state = AcState(power=True, mode=Mode.COOL, temperature=23, fan=Fan.LOW, vertical=Vertical.HIGHEST, horizontal=Horizontal.FAR_LEFT)
        assert decode(library.get_raw_timings())[-1].hex() == state.message(message_format).hex(), series
