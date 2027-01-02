"""Packed text, one Z-character in each step."""

from deity_informant_ir import Op, Opcode as O

from ._decode import fresh
from ._frames import ret, unpack
from ._ir import MD, PHASE, RK, RP, TA, TH, TK, TP, TS, byte, const
from ._objects import Objects

PUNCTUATION = b"\0\r0123456789.,!?_#'\"/\\-:()"
_NORMAL, _HIGH, _LOW, _NEWLINE, _EMPTY = 0, 4, 5, 6, 7


def _alphabet(b, index, row):
    """The ZSCII code of a place in the alphabets, from the story's table if it has one."""
    code = b.temp(1)
    b.move(code, b.add(index, 97))
    with b.when(b.equal(row, const(1, 1))):
        b.move(code, b.add(index, 39))
    with b.when(b.equal(row, const(2, 1))):
        place = b.shift(b.zext(b.add(index, -52), 2), 3)
        found = const(0, 8)
        for start in range(0, len(PUNCTUATION), 8):
            chunk = const(int.from_bytes(PUNCTUATION[start : start + 8], "little"), 8)
            count = b.sub(place, const(8 * start))
            found = b.op(O.INT_OR, found, b.op(O.INT_RIGHT, chunk, count))
        b.move(code, byte(found))
    if b.version >= 5:
        table = b.header(0x34)
        with b.when(b.differs(table, const(0))):
            b.move(code, b.load(b.add(table, b.zext(index, 2)), "text"))
    return code


def _start(b, ins):
    """Point TP at the text. The result is whether an object has no name, as object 0."""
    if ins.name in ("print", "print_ret"):
        b.move(TP, const(b.pc + 1, 4))
        return const(0, 1)
    value = ins.values(b)[0]
    if ins.name == "print_addr":
        b.move(TP, value)
        return const(0, 1)
    if ins.name == "print_paddr":
        b.move(TP, unpack(b, value, 0x2A))
        return const(0, 1)
    objects, empty = Objects(b), b.temp(1)
    b.move(empty, const(1, 1))
    with b.when(b.differs(value, const(0))):
        name = b.word(objects.entry(value, objects.fields.properties))
        b.move(TP, b.add(name, 1))
        b.move(empty, b.equal(b.load(name), const(0, 1)))
    return empty


def _enter(b, mode, z, last):
    """Go into the abbreviation that the mode and the Z-character name."""
    number = b.add(b.shift(b.zext(b.add(mode, -1), 2), 5), b.zext(z, 2))
    entry = b.word(b.add(b.header(0x18), b.shift(number, 1)))
    b.move(RP, TP)
    b.move(RK, TK)
    b.move(TP, b.shift(b.zext(entry), 1))
    b.move(TK, const(0, 1))
    b.move(TA, b.add(b.shift(last, 1), 1))
    b.move(MD, const(_NORMAL, 1))


def _plain(b, z, char, shown):
    """A Z-character outside an abbreviation's number and an escape."""
    row = b.op(O.COPY, TS)
    b.move(TS, const(0, 1))
    with b.when(b.equal(z, const(0, 1))):
        b.move(char, const(32))
        b.move(shown, const(1, 1))
    with b.when(b.less(b.add(z, -1), const(3, 1))):
        b.move(MD, z)
    with b.when(b.less(b.add(z, -4), const(2, 1))):
        b.move(TS, b.add(z, -3))
    with b.when(b.less(const(5, 1), z)):
        third = b.equal(row, const(2, 1))
        escape = b.both(third, b.equal(z, const(6, 1)))
        line = b.both(third, b.equal(z, const(7, 1)))
        b.move(shown, b.invert(escape))
        with b.when(escape):
            b.move(MD, const(_HIGH, 1))
        with b.when(line):
            b.move(char, const(13))
        with b.unless(b.join(escape, line)):
            index = b.add(b.mul(row, const(26, 1)), b.add(z, -6))
            b.move(char, _alphabet(b, index, row))


def _character(b, char, shown, over):
    """Take the Z-character at TP in the mode MD."""
    word = b.word(TP, "text")
    count = b.sub(const(10, 1), b.mul(TK, const(5, 1)))
    z = byte(b.mask(b.op(O.INT_RIGHT, word, count), 31))
    last = b.both(b.equal(TK, const(2, 1)), byte(b.shift(word, -15)))
    b.adjust(TK, 1)
    with b.when(b.equal(TK, const(3, 1))):
        b.move(TK, const(0, 1))
        b.adjust(TP, 2)
    mode = b.op(O.COPY, MD)
    abbreviation = b.less(b.add(mode, -1), const(3, 1))
    ended = b.both(last, b.invert(abbreviation))
    with b.when(b.equal(mode, const(_LOW, 1))):
        b.move(char, b.add(b.shift(b.zext(TH, 2), 5), b.zext(z, 2)))
        b.move(shown, const(1, 1))
        b.move(MD, const(_NORMAL, 1))
    with b.when(b.equal(mode, const(_HIGH, 1))):
        b.move(TH, z)
        b.move(MD, const(_LOW, 1))
    with b.when(abbreviation):
        _enter(b, mode, z, last)
    with b.when(b.equal(mode, const(_NORMAL, 1))):
        _plain(b, z, char, shown)
    with b.when(ended):
        nested = b.mask(TA, 1)
        b.move(over, b.join(b.invert(nested), b.shift(TA, -1)))
        with b.when(nested):
            b.move(TP, RP)
            b.move(TK, RK)
            b.move(TA, const(0, 1))
            b.move(TS, const(0, 1))
            b.move(MD, const(_NORMAL, 1))


def _print(b, ins):
    with b.when(fresh(b)):
        empty = _start(b, ins)
        for register in (TK, TS, TA):
            b.move(register, const(0, 1))
        b.move(MD, b.mul(empty, const(_EMPTY, 1)))
        b.move(PHASE, const(1, 1))
    char, shown, over = b.zero(2), b.zero(), b.zero()
    done = b.equal(MD, const(_EMPTY, 1))
    with b.when(b.equal(MD, const(_NEWLINE, 1))):
        b.move(char, const(13))
        b.move(shown, const(1, 1))
        b.move(done, const(1, 1))
    with b.when(b.less(MD, const(_NEWLINE, 1))):
        _character(b, char, shown, over)
        if ins.name == "print_ret":
            with b.when(over):
                b.move(MD, const(_NEWLINE, 1))
        else:
            b.move(done, over)
    with b.when(shown):
        b.emit(char)
    with b.unless(done):
        b.again()
    b.move(PHASE, const(0, 1))
    if ins.name == "print_ret":
        return ret(b, const(1))
    return Op(O.BRANCHIND, (TP,)) if ins.name == "print" else None


STEPPED = dict.fromkeys(
    ("print", "print_ret", "print_addr", "print_paddr", "print_obj"), _print
)
