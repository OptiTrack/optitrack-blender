# CLAUDE SESS 2026-12-17: new file for PB-6, Motive's timecode as one small type
# that the receiver, the keying in ActionRepository and the panels all share.
# Implements Timecode, the SMPTE timecode Motive streams with each frame.
# - Decodes NatNet's packed timecode
# - Formats it for display

from typing import NamedTuple


class Timecode(NamedTuple):
    """One frame's timecode. As a tuple, it keys straight into the object's
    5-value timecode property, and that property's value converts back with
    Timecode(*values)."""

    hours: int
    minutes: int
    seconds: int
    frames: int
    subframe: int

    @classmethod
    def from_natnet(cls, timecode: int, subframe: int) -> "Timecode":
        """Decodes NatNet's timecode, which packs hours, minutes, seconds and
        frames into one byte each, hours highest."""
        return cls(
            timecode >> 24 & 0xFF,
            timecode >> 16 & 0xFF,
            timecode >> 8 & 0xFF,
            timecode & 0xFF,
            subframe,
        )

    def __str__(self) -> str:
        """Formats the timecode as HH:MM:SS:FF.subframe."""
        return (
            f"{self.hours:02}:{self.minutes:02}:{self.seconds:02}:"
            f"{self.frames:02}.{self.subframe}"
        )
