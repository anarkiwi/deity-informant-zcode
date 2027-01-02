"""Packed text, one Z-character in each step."""

from typing import NamedTuple

from deity_informant_ir import Opcode as O, Value

from ._decode import fresh
from ._frames import ret, unpack
from ._ir import MD, PHASE, RK, RP, TA, TH, TK, TP, TS, byte, const
from ._objects import Objects

_PUNCTUATION = b"\0\r0123456789.,!?_#'\"/\\-:()"
_NORMAL, _HIGH, _LOW, _NEWLINE, _EMPTY = 0, 4, 5, 6, 7


def _alphabet(b, index, row, used):
    """The ZSCII code of a place in the alphabets, from the story's table if it has one."""
    place = b.zext(b.add(index, -52), 2)
    found = const(0, 8)
    for start in range(0, len(_PUNCTUATION), 8):
        chunk = const(int.from_bytes(_PUNCTUATION[start : start + 8], "little"), 8)
        count = b.mul(b.sub(place, const(start)), const(8))
        found = b.op(O.INT_OR, found, b.op(O.INT_RIGHT, chunk, count))
    code = b.select(b.equal(row, const(1, 1)), b.add(index, 39), byte(found))
    code = b.select(b.equal(row, const(0, 1)), b.add(index, 97), code)
    if b.version >= 5:
        table = b.header(0x34)
        custom = b.differs(table, const(0))
        where = b.guarded(b.both(used, custom), b.add(table, b.zext(index, 2)))
        code = b.select(custom, b.load(where, "text"), code)
    return b.zext(code, 2)


def _start(b, ins, first):
    """The address of the text, and whether an object has no name."""
    if ins.name in ("print", "print_ret"):
        return const(b.pc + 1, 4), const(0, 1)
    value = ins.values(b, first)[0]
    if ins.name == "print_addr":
        return b.zext(value), const(0, 1)
    if ins.name == "print_paddr":
        return unpack(b, value, 0x2A), const(0, 1)
    objects = Objects(b)
    name = b.word(objects.entry(value, objects.fields.properties))
    return b.zext(b.add(name, 1)), b.equal(b.load(name), const(0, 1))


class _Read(NamedTuple):
    """The Z-character of a step and the place after it."""

    mode: Value
    row: Value
    inside: Value
    wide: Value
    last: Value
    stepped: Value
    after: Value


class _Kind(NamedTuple):
    """What the Z-character is in the step's mode."""

    normal: Value
    abbreviation: Value
    high: Value
    newline: Value
    escape: Value


def _read(b, ins):
    first = fresh(b)
    start, empty = _start(b, ins, first)
    later = b.invert(first)
    at = b.select(first, start, TP)
    place, row, inside = b.mul(TK, later), b.mul(TS, later), b.mul(TA, later)
    mode = b.select(first, b.mul(empty, const(_EMPTY, 1)), MD)
    consume = b.less(mode, const(_NEWLINE, 1))
    word = b.word(b.guarded(consume, at), "text")
    count = b.sub(const(10, 1), b.mul(place, const(5, 1)))
    wide = b.mask(b.op(O.INT_RIGHT, word, count), 31)
    last = b.both(b.equal(place, const(2, 1)), byte(b.shift(word, -15)), consume)
    stepped = b.add(place, 1)
    wrap = b.equal(stepped, const(3, 1))
    stepped = b.mul(stepped, b.invert(wrap))
    after = b.add(at, b.shift(b.zext(b.both(wrap, consume)), 1))
    return _Read(mode, row, inside, wide, last, stepped, after)


def _kinds(b, read):
    """The kind of the Z-character, the ZSCII code it shows and whether it shows one."""
    mode, row, z = read.mode, read.row, byte(read.wide)
    normal = b.equal(mode, const(_NORMAL, 1))
    abbreviation = b.less(b.add(mode, -1), const(3, 1))
    high, low = b.equal(mode, const(_HIGH, 1)), b.equal(mode, const(_LOW, 1))
    newline = b.equal(mode, const(_NEWLINE, 1))
    third = b.equal(row, const(2, 1))
    escape = b.both(normal, third, b.equal(z, const(6, 1)))
    line = b.both(normal, third, b.equal(z, const(7, 1)))
    plain = b.both(normal, b.less(const(5, 1), z), b.invert(b.join(escape, line)))
    space = b.both(normal, b.equal(z, const(0, 1)))
    index = b.add(b.mul(row, const(26, 1)), b.add(z, -6))
    char = b.mul(_alphabet(b, index, row, plain), b.zext(plain, 2))
    char = b.add(char, b.mul(const(32), b.zext(space, 2)))
    char = b.add(char, b.mul(const(13), b.zext(b.join(line, newline), 2)))
    code = b.add(b.shift(b.zext(TH, 2), 5), read.wide)
    char = b.add(char, b.mul(code, b.zext(low, 2)))
    shown = b.join(space, line, plain, low, newline)
    return _Kind(normal, abbreviation, high, newline, escape), char, shown


def _advance(b, ins, read, kind):
    """Move the text registers past the Z-character. The result is whether the text is done."""
    z, abbreviation = byte(read.wide), kind.abbreviation
    table = b.word(b.guarded(abbreviation, const(0x18, 4)))
    number = b.add(b.shift(b.zext(b.add(read.mode, -1), 2), 5), read.wide)
    entry = b.word(b.guarded(abbreviation, b.add(table, b.shift(number, 1))))
    ended = b.both(read.last, b.invert(abbreviation))
    nested = b.mask(read.inside, 1)
    back = b.both(ended, nested)
    over = b.both(ended, b.join(b.invert(nested), b.shift(read.inside, -1)))
    inner = b.shift(b.zext(entry), 1)
    b.move(TP, b.select(abbreviation, inner, b.select(back, RP, read.after)))
    b.move(TK, b.mul(b.select(back, RK, read.stepped), b.invert(abbreviation)))
    b.move(RP, b.select(abbreviation, read.after, RP))
    b.move(RK, b.select(abbreviation, read.stepped, RK))
    entered = b.add(b.shift(read.last, 1), 1)
    b.move(TA, b.select(abbreviation, entered, b.mul(read.inside, b.invert(back))))
    shifts = b.both(kind.normal, b.less(b.add(z, -4), const(2, 1)))
    b.move(TS, b.mul(b.add(z, -3), b.both(shifts, b.invert(back))))
    b.move(TH, b.select(kind.high, z, TH))
    starts = b.both(kind.normal, b.less(b.add(z, -1), const(3, 1)))
    following = b.add(b.mul(z, starts), b.shift(kind.escape, 2))
    following = b.mul(
        b.add(following, b.mul(kind.high, const(_LOW, 1))), b.invert(back)
    )
    if ins.name == "print_ret":
        following = b.select(over, const(_NEWLINE, 1), following)
        done = kind.newline
    else:
        done = b.join(over, b.equal(read.mode, const(_EMPTY, 1)))
    b.move(MD, following)
    b.move(PHASE, b.invert(done))
    return done


def _print(b, ins):
    read = _read(b, ins)
    kind, char, shown = _kinds(b, read)
    done = _advance(b, ins, read, kind)
    b.table(char, shown)
    hidden = b.invert(shown)
    b.leave(b.both(hidden, b.invert(done)), b.pc)
    if ins.name != "print_ret":
        b.leave(hidden)
    b.show(char)
    b.leave(b.invert(done), b.pc)
    return ret(b, const(1)) if ins.name == "print_ret" else None


STEPPED = dict.fromkeys(
    ("print", "print_ret", "print_addr", "print_paddr", "print_obj"), _print
)
