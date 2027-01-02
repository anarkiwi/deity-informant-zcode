"""Test explicit phrase references and ZSCII escapes."""

from struct import pack

from deity_informant_zcode.literal import choices


def test_phrases():
    """Retain the phrase identity and consume escaped units atomically."""
    assert (
        choices(
            pack(
                ">HHH",
                6 << 10 | 2 << 5 | 4,
                5 << 10 | 6 << 5 | 3,
                0x8000 | 2 << 10 | 5 << 5 | 5,
            )
        )
        == "1a36,0z98,0s2"
    )
    assert choices(pack(">H", 0x8000 | 4 << 10 | 6 << 5 | 1)) == "1a-1"
    assert choices(pack(">H", 0x8000 | 5 << 5 | 6)) == "1z-1"


def test_sentence_space():
    """The reserved newline position ignores a custom alphabet."""
    alphabet = bytes([11]) * 78
    assert choices(pack(">H", 0x8000 | 6 << 10 | 5 << 5 | 7), alphabet) == "0p0"
