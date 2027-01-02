"""Lines and keys from the host, and the division of a line into dictionary words."""

from deity_informant_ir import Opcode as O

from ._ir import A0, A1, A2, A3, ACC, CH, CNT, END, I, J, KEY, N, PHASE, WS, X, Y, ZC
from ._ir import const, part
from ._text import PUNCTUATION

_LINE, _CHAR, _END, _WORD, _SEPARATOR, _NEXT, _ENCODE, _FIND = range(1, 9)
_PLACES = [*range(52), *range(54, 78)]


def _text(b, index):
    """A character of the text at A0."""
    return b.load(b.add(A0, index))


def _divide(b):
    """Start the division of the text at A0 into the parse table at A1."""
    b.move(CNT, const(0, 1))
    with b.when(b.equal(A2, const(0))):
        b.move(A2, b.header(0x08))
    if b.version >= 5:
        b.move(I, const(2))
        b.move(END, b.add(b.zext(_text(b, const(1)), 2), 2))
        b.go(_WORD)
    else:
        b.move(I, const(1))
        b.move(END, const(1))
        b.go(_END)


def _encode(b):
    """Start the encoding of the characters from WS to I."""
    b.move(Y, WS)
    b.move(ACC, const(0, 8))
    b.move(ZC, const(0, 1))
    b.go(_ENCODE)


def _words(b):
    """Find each word of the text, one character or separator in each step."""
    with b.phase(_END):
        with b.when(b.differs(_text(b, END), const(0, 1))):
            b.adjust(END, 1)
            b.again()
        b.go(_WORD)
    with b.phase(_WORD):
        more = b.both(b.less(I, END), b.less(CNT, b.load(A1)))
        with b.unless(more):
            b.store(b.add(A1, 1), CNT)
        with b.when(more):
            char = _text(b, I)
            with b.when(b.equal(char, const(32, 1))):
                b.adjust(I, 1)
                b.again()
            b.move(WS, I)
            b.move(CH, char)
            b.move(J, const(0, 1))
            b.go(_SEPARATOR)
    with b.phase(_SEPARATOR):
        with b.unless(b.less(J, b.load(A2))):
            b.adjust(I, 1)
            b.go(_NEXT)
        with b.when(b.equal(b.load(b.add(b.add(A2, 1), b.zext(J, 2))), CH)):
            with b.when(b.equal(I, WS)):
                b.adjust(I, 1)
            _encode(b)
        b.adjust(J, 1)
        b.again()
    with b.phase(_NEXT):
        with b.unless(b.less(I, END)):
            _encode(b)
        char = _text(b, I)
        with b.when(b.equal(char, const(32, 1))):
            _encode(b)
        b.move(CH, char)
        b.move(J, const(0, 1))
        b.go(_SEPARATOR)


def _put(b, size, code):
    """Add a Z-character to the encoded text, unless it is full."""
    with b.when(b.less(ZC, const(size, 1))):
        wide = b.temp(8)
        b.move(wide, code)
        b.move(ACC, b.op(O.INT_OR, b.op(O.INT_LEFT, ACC, const(5, 1)), wide))
        b.adjust(ZC, 1)


def _place(b, char):
    """The place of a character in the alphabets, or 255."""
    place = b.temp(1)
    b.move(place, const(255, 1))
    for row, first in enumerate(b"aA"):
        with b.when(b.less(b.add(char, -first), const(26, 1))):
            b.move(place, b.add(char, 26 * row - first))
    for index in reversed(_PLACES[52:]):
        with b.when(b.equal(char, const(PUNCTUATION[index - 52], 1))):
            b.move(place, const(index, 1))
    if b.version >= 5:
        table = b.header(0x34)
        with b.when(b.differs(table, const(0))):
            b.move(place, const(255, 1))
            for index in reversed(_PLACES):
                with b.when(b.equal(b.load(b.add(table, index)), char)):
                    b.move(place, const(index, 1))
    return place


def _character(b, size, char):
    """Add the Z-characters of one character."""
    with b.when(b.equal(char, const(32, 1))):
        _put(b, size, const(0, 1))
    with b.unless(b.equal(char, const(32, 1))):
        place = _place(b, char)
        found = b.less(place, const(78, 1))
        with b.when(found):
            row = b.add(b.less(const(25, 1), place), b.less(const(51, 1), place))
            with b.when(b.differs(row, const(0, 1))):
                _put(b, size, b.add(row, 3))
            _put(b, size, b.add(b.sub(place, b.mul(row, const(26, 1))), 6))
        with b.unless(found):
            for code in (const(5, 1), const(6, 1), b.shift(char, -5), b.mask(char, 31)):
                _put(b, size, code)


def _encoded(b):
    """The words of the encoded text in ACC."""
    words = []
    for i in reversed(range(2 if b.version == 3 else 3)):
        word = b.temp(2)
        b.move(word, b.op(O.INT_RIGHT, ACC, const(15 * i, 1)))
        words.append(b.mask(word, 0x7FFF))
    return [*words[:-1], b.op(O.INT_OR, words[-1], 0x8000)]


def _codes(b):
    """Encode the characters from Y to I into ACC, one in each step, and fill it."""
    size = 6 if b.version == 3 else 9
    with b.when(b.both(b.less(Y, I), b.less(ZC, const(size, 1)))):
        char = _text(b, Y)
        b.adjust(Y, 1)
        _character(b, size, char)
        b.again()
    for _ in range(size):
        _put(b, size, const(5, 1))


def _find(b):
    """Look the encoded word up, one dictionary entry in each step, and record it."""
    with b.phase(_ENCODE):
        _codes(b)
        head = b.add(b.add(A2, 1), b.zext(b.load(A2), 2))
        count = b.temp(2)
        b.move(count, b.word(b.add(head, 1)))
        with b.when(b.less(const(0x7FFF), count)):
            b.move(count, b.sub(const(0), count))
        b.move(X, b.add(head, 3))
        b.move(Y, count)
        b.go(_FIND)
    with b.phase(_FIND):
        word = b.zero(2)
        with b.when(b.differs(Y, const(0))):
            same = [
                b.equal(b.word(b.add(X, 2 * i)), value)
                for i, value in enumerate(_encoded(b))
            ]
            with b.unless(b.both(*same)):
                size = b.load(b.add(b.add(A2, 1), b.zext(b.load(A2), 2)))
                b.op(O.INT_ADD, X, b.zext(size, 2), dst=X)
                b.adjust(Y, -1)
                b.again()
            b.move(word, X)
        with b.unless(b.both(b.equal(word, const(0)), b.differs(A3, const(0)))):
            entry = b.add(b.add(A1, 2), b.shift(b.zext(CNT, 2), 2))
            b.store(entry, word)
            b.store(b.add(entry, 2), part(b.sub(I, WS), 0))
            b.store(b.add(entry, 3), part(WS, 0))
        b.adjust(CNT, 1)
        b.go(_WORD)


def _line(b, ins):
    """Take a line from the instruction's port into the text buffer at A0."""
    with b.phase(_LINE):
        b.move(N, b.answer(ins.number, 1))
        size = b.load(A0)
        if b.version >= 5:
            typed = _text(b, const(1))
            b.move(I, b.add(b.zext(typed, 2), 2))
            room = b.mul(b.sub(size, typed), b.invert(b.less(size, typed)))
        else:
            b.move(I, const(1))
            room = b.sub(size, b.differs(size, const(0, 1)))
        b.move(END, b.add(I, b.zext(room, 2)))
        b.go(_CHAR)
    with b.phase(_CHAR):
        with b.when(b.differs(N, const(0))):
            char = b.answer(ins.number, 1)
            b.adjust(N, -1)
            with b.when(b.less(I, END)):
                b.store(b.add(A0, I), char)
                b.adjust(I, 1)
            b.again()
        if b.version >= 5:
            b.store(b.add(A0, 1), part(b.add(I, -2), 0))
        else:
            b.store(b.add(A0, I), const(0, 1))
        b.move(KEY, b.answer(ins.number, 1))
        with b.when(b.differs(A1, const(0))):
            _divide(b)


def read(b, ins):
    """sread and aread: wait for the host, then take and divide its line."""
    with b.phase(0):
        values = ins.values(b)
        b.move(A0, values[0])
        b.move(A1, values[1] if len(values) > 1 else const(0))
        b.move(A2, const(0))
        b.move(A3, const(0))
        b.ask(ins.number, values)
        b.move(PHASE, const(_LINE, 1))
        b.wait()
    _line(b, ins)
    _words(b)
    _find(b)
    b.move(PHASE, const(0, 1))
    ins.result(b, b.zext(KEY, 2))


def tokenise(b, ins):
    """Divide a text into the words of a dictionary."""
    with b.phase(0):
        values = [*ins.values(b), const(0), const(0)]
        for latch, value in zip((A0, A1, A2, A3), values):
            b.move(latch, value)
        _divide(b)
    _words(b)
    _find(b)
    b.move(PHASE, const(0, 1))


def encode_text(b, ins):
    """Encode part of a text as a dictionary word."""
    with b.phase(0):
        values = ins.values(b)
        text, length, start, coded = (values[i] for i in range(4))
        b.move(A0, text)
        b.move(A1, coded)
        b.move(WS, start)
        b.move(I, b.add(start, length))
        _encode(b)
    with b.phase(_ENCODE):
        _codes(b)
        for i, word in enumerate(_encoded(b)):
            b.store(b.add(A1, 2 * i), word)
    b.move(PHASE, const(0, 1))


STEPPED = {
    "sread": read,
    "aread": read,
    "tokenise": tokenise,
    "encode_text": encode_text,
}
