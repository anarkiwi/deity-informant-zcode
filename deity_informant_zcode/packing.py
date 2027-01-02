"""Packed routine addresses in the story header."""


def routine_terms(data):
    """Return the address scale and byte offset for nonzero packed routines."""
    version = data[0]
    scale = 2 if version == 3 else 8 if version == 8 else 4
    offset = 8 * int.from_bytes(data[40:42], "big") if version in (6, 7) else 0
    return scale, offset
