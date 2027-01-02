"""Decode one Z-machine instruction: operands, store variable, branch and inline text."""

from dataclasses import dataclass

from deity_informant_ir import Value

from ._frames import ret
from ._ir import LATCHES, PHASE, const
from ._opcodes import DECODE

TEXT_LIMIT = 4096
CLASSES = {"TWO": 0, "ONE": 0x80, "ZERO": 0xB0, "VAR": 0xE0, "EXT": 0x100}


@dataclass(slots=True)
class Ins:
    """One decoded instruction: its name, port number, operands, store variable and branch."""

    name: str
    number: int
    operands: list
    store: int | None = None
    branch: tuple | None = None

    def values(self, b, first=None):
        """The operands in order. With ``first``, variables are read into latches where it
        is set and a later step of the instruction takes the latches."""
        out = []
        for latch, (variable, item) in zip(LATCHES * 2, self.operands):
            if not variable:
                out.append(item)
            elif first is None:
                out.append(b.read(item))
            else:
                b.move(latch, b.select(first, b.read(item, first), latch))
                out.append(latch)
        return out

    def result(self, b, value):
        """Store a result in the instruction's variable, if it has one."""
        if self.store is not None:
            b.write(self.store, value)

    def jump(self, b, flag):
        """Branch where ``flag`` agrees with the sense, to an address or by returning."""
        sense, offset = self.branch
        if offset in (0, 1):
            b.leave(flag if not sense else b.invert(flag))
            return ret(b, const(offset))
        b.leave(flag if sense else b.invert(flag), b.fall + offset - 2)
        return None


def fresh(b):
    """Whether this is the first step of an instruction that repeats."""
    return b.equal(PHASE, const(0, 1))


def _types(values):
    found = []
    for value in values:
        for shift in (6, 4, 2, 0):
            kind = value >> shift & 3
            if kind == 3:
                return found
            found.append(kind)
    return found


def _form(b):
    """The opcode class, its number and the operand types."""
    first = b.fetch("opcode").offset
    if first == 0xBE and b.version >= 4:
        return "EXT", b.fetch("opcode").offset, _types([b.fetch().offset])
    if first >= 0xC0:
        kind, number = ("VAR" if first & 0x20 else "TWO"), first & 31
        wide = 2 if kind == "VAR" and number in (12, 26) else 1
        return kind, number, _types([b.fetch().offset for _ in range(wide)])
    if first >= 0x80:
        kind = first >> 4 & 3
        return ("ZERO", first & 15, []) if kind == 3 else ("ONE", first & 15, [kind])
    return "TWO", first & 31, [2 if first & 0x40 else 1, 2 if first & 0x20 else 1]


def _operand(b, kind):
    parts = [b.fetch() for _ in range(2 if kind == 0 else 1)]
    value = int.from_bytes(bytes(part.offset for part in parts), "big")
    if kind == 2:
        return True, value
    return False, Value(
        "c", value, 2, tuple(part.origins[0] for part in reversed(parts))
    )


def decode(b):
    """Consume the instruction at the builder's site. Constants keep their byte addresses."""
    kind, number, types = _form(b)
    if (b.version, kind, number) not in DECODE:
        raise ValueError(f"undefined opcode {kind}:{number} in version {b.version}")
    name, flags = DECODE[b.version, kind, number]
    ins = Ins(name, number + CLASSES[kind], [_operand(b, kind) for kind in types])
    if "S" in flags:
        ins.store = b.fetch().offset
    if "B" in flags:
        first = b.fetch().offset
        offset = first & 63
        if not first & 0x40:
            offset = ((offset << 8 | b.fetch().offset) ^ 0x2000) - 0x2000
        ins.branch = (bool(first & 0x80), offset)
    while "T" in flags:
        if b.fetch().offset & 0x80:
            flags = ""
        b.fetch()
    return ins
