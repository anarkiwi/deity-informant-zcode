"""Preserve the identity of dynamic phrases and explicit character escapes."""

from struct import iter_unpack


def _characters(data):
    for (word,) in iter_unpack(">H", data):
        yield word >> 10 & 31
        yield word >> 5 & 31
        yield word & 31


def choices(data, alphabet=b""):
    """Record literal runs between substitutions without retaining encoded words."""
    chars = _characters(data)
    plain = 0
    shift = 0
    parts = []
    for code in chars:
        if shift and code < 6:
            parts.append(f"{plain}s{shift}")
            plain = 0
        if code in (4, 5):
            shift = code - 3
            continue
        if 1 <= code <= 3:
            index = next(chars, None)
            if index is None:
                parts.append(f"{plain}a-{code}")
                return ",".join(parts)
            parts.append(f"{plain}a{(code-1)*32+index}")
            plain = 0
        elif shift == 2 and code == 6:
            high = next(chars, None)
            low = next(chars, None)
            if low is None:
                parts.append(f"{plain}z{-1 if high is None else -high-2}")
                return ",".join(parts)
            parts.append(f"{plain}z{high*32+low}")
            plain = 0
        elif (
            alphabet
            and code >= 6
            and (shift, code) != (2, 7)
            and alphabet[shift * 26 + code - 6] in (11, 32)
        ):
            parts.append(f"{plain}p{shift*26+code-6}")
            plain = 0
        else:
            plain += 1
        shift = 0
    if shift == 1:
        parts.append(f"{plain}s1")
    return ",".join(parts)
