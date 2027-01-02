"""Z-machine registers, frames, variables and IR emission over byte-addressed memory."""

from contextlib import contextmanager

from deity_informant_ir import Address, Op, Opcode as O, Value
from deity_informant_ir import provider
from deity_informant_ir.provider import part

MOD = 1 << 24
FRAME = 12
HOST = 0
NAMES = ("sp", "fp", "sb", "s3p", "tp", "rp", "pc")
SP, FP, SB, S3P, TP, RP, PC = (Value("r", 4 * i, 4, ()) for i in range(len(NAMES)))
WORDS = ("s3t", "s3n", "a0", "a1", "a2", "a3", "x", "y", "i", "end", "ws", "n", "depth")
S3T, S3N, A0, A1, A2, A3, X, Y, I, END, WS, N, DEPTH = (
    Value("r", 4 * len(NAMES) + 2 * i, 2, ()) for i in range(len(WORDS))
)
LATCHES = (A0, A1, A2, A3)
BYTES = (
    "s3d",
    "phase",
    "tk",
    "ts",
    "md",
    "th",
    "rk",
    "ta",
    "cnt",
    "ch",
    "j",
    "zc",
    "key",
)
S3D, PHASE, TK, TS, MD, TH, RK, TA, CNT, CH, J, ZC, KEY = (
    Value("r", 4 * len(NAMES) + 2 * len(WORDS) + i, 1, ()) for i in range(len(BYTES))
)
ACC = Value("r", 4 * len(NAMES) + 2 * len(WORDS) + len(BYTES), 8, ())
REGISTER_BYTES = ACC.offset + ACC.width
TEXT_PORT = 0
DEFAULT = "äöüÄÖÜß»«ëïÿËÏáéíóúýÁÉÍÓÚÝàèìòùÀÈÌÒÙâêîôûÂÊÎÔÛåÅøØãñõÃÑÕæÆçÇþðÞÐ£œŒ¡¿"
TABLE_PORT = 3


def byte(value, index=0):
    """One byte of a register or temporary, counted from its least significant."""
    return Value(value.space, value.offset + index, 1, ())


def const(value, width=2):
    """A constant, by default a word."""
    return provider.const(value, width)


class Verbs(provider.Builder):
    """Integer operations, conditions and exits of one instruction."""

    address_bits = 24
    pointer_bytes = 4
    byte_order = "big"

    def __init__(self, site, data, version):
        super().__init__(site, data)
        self.version = version
        self.pc = site.pc.offset

    def move(self, dst, src):
        self.op(O.COPY if src.width >= dst.width else O.INT_ZEXT, src, dst=dst)

    def sub(self, left, right):
        """A difference as wide as ``left``."""
        return self.op(O.INT_SUB, left, right)

    def mul(self, left, right, width=None):
        """A product, as wide as ``left`` unless ``width`` is given."""
        return self.op(O.INT_MULT, left, right, dst=self.temp(width) if width else None)

    def both(self, first, *rest):
        """The bitwise and of all values."""
        for value in rest:
            first = self.op(O.INT_AND, first, value)
        return first

    def equal(self, left, right):
        """A one-byte flag: the values are equal. An integer is as wide as ``left``."""
        return self.op(O.INT_EQUAL, left, right)

    def differs(self, left, right):
        """A one-byte flag: the values differ."""
        return self.op(O.INT_NOTEQUAL, left, right)

    def less(self, left, right):
        """A one-byte flag: ``left`` is below ``right``, unsigned."""
        return self.op(O.INT_LESS, left, right)

    def invert(self, flag):
        """The other value of a one-byte flag."""
        return self.op(O.INT_XOR, flag, 1)

    def signed_less(self, left, right):
        """A one-byte flag: ``left`` is below ``right`` as signed words."""
        return self.less(
            self.op(O.INT_XOR, left, 0x8000), self.op(O.INT_XOR, right, 0x8000)
        )

    def when(self, flag):
        """Run the operations of the body only where the one-byte ``flag`` is 1."""
        return self.unless(self.invert(flag))

    def zero(self, width=1):
        """A temporary that holds 0 until operations a condition guards assign it."""
        value = self.temp(width)
        self.move(value, const(0, width))
        return value

    def leave(self, flag=None, target=None):
        """Leave for ``target``, by default the next instruction: where ``flag`` is set, or
        from guarded operations without one."""
        target = self.fall if target is None else target
        opcode, inputs = (O.BRANCH, ()) if flag is None else (O.CBRANCH, (flag,))
        self.ops.append(Op(opcode, inputs, aux=target))

    def again(self):
        """End the step, with the instruction to go on in its next one."""
        self.repeat(const(1, 1))

    @contextmanager
    def phase(self, number):
        """Operations of the step whose PHASE is ``number``."""
        with self.when(self.equal(PHASE, const(number, 1))):
            yield

    def go(self, number):
        """Go on with the phase ``number`` in the next step."""
        self.move(PHASE, const(number, 1))
        self.again()

    def wait(self):
        """Hand over to the host, which resumes this instruction or replaces the state."""
        self.move(PC, const(self.pc, 4))
        self.leave(target=HOST)


class Memory(Verbs):
    """Big-endian memory and the story header."""

    def word(self, address, role="data", size=2):
        """A big-endian value of ``size`` bytes."""
        return self.load(address, role, size)

    def header(self, offset):
        """A word of the story header."""
        return self.word(const(offset, 2))


class Builder(Memory):
    """The stack, variables, text output and host ports of one instruction."""

    def pop(self):
        """Remove the top of the stack."""
        self.adjust(SP, -2)
        return self.word(SP, "stack")

    def push(self, value):
        """Add a word to the stack."""
        self.store(SP, value, "stack")
        self.adjust(SP, 2)

    def local(self, number):
        """The address of a local variable, 1 to 15."""
        return self.add(FP, FRAME + 2 * (number - 1))

    def global_(self, number):
        """The address of a global variable, 16 to 255."""
        return self.add(self.header(0x0C), 2 * (number - 16))

    def place(self, number):
        """The address of a local or global variable."""
        return self.local(number) if number < 16 else self.global_(number)

    def read(self, number):
        """A variable by its number, which pops the stack for 0."""
        if number == 0:
            return self.pop()
        return self.word(self.place(number), "stack" if number < 16 else "data")

    def write(self, number, value):
        """Assign a variable by its number, which pushes to the stack for 0."""
        if number == 0:
            self.push(value)
        else:
            self.store(self.place(number), value, "stack" if number < 16 else "data")

    def slot(self, number, top):
        """The address of the variable that the value ``number`` names, with ``top`` for 0."""
        low = byte(number) if number.space != "c" else const(number.offset, 1)
        place = self.temp(4)
        self.move(place, top)
        with self.when(self.differs(low, const(0, 1))):
            local = self.less(low, const(16, 1))
            with self.when(local):
                self.move(
                    place,
                    self.add(self.add(FP, FRAME - 2), self.shift(self.zext(low), 1)),
                )
            with self.unless(local):
                base = self.sub(self.header(0x0C), const(32))
                self.move(place, self.add(base, self.shift(self.zext(low, 2), 1)))
        return place

    def extra(self):
        """How many characters the story has from ZSCII 155 up."""
        count = self.temp(1)
        self.move(count, const(len(DEFAULT), 1))
        if self.version >= 5:
            extension = self.header(0x36)
            with self.when(self.differs(extension, const(0))):
                with self.when(self.less(const(2), self.word(extension))):
                    table = self.word(self.add(extension, 6))
                    with self.when(self.differs(table, const(0))):
                        self.move(count, self.load(table))
        return count

    def table(self, char):
        """Store a ZSCII character in the selected memory table, if there is one: nothing for
        0, and a question mark for a code that prints no character."""
        with self.when(
            self.both(self.differs(S3D, const(0, 1)), self.differs(char, const(0)))
        ):
            stored = self.temp(1)
            self.move(stored, const(ord("?"), 1))
            known = self.join(
                self.equal(char, const(13)),
                self.less(self.add(char, -32), const(95)),
                self.less(self.add(char, -155), self.zext(self.extra(), 2)),
            )
            with self.when(known):
                self.move(stored, part(char, 0))
            self.store(self.add(self.add(S3T, 2), S3N), stored)
            self.adjust(S3N, 1)

    def show(self, char):
        """Send a ZSCII character to the port of the stream it goes to."""
        on = self.differs(S3D, const(0, 1))
        for port, guard in ((TEXT_PORT, self.unless), (TABLE_PORT, self.when)):
            with guard(on):
                self.tell(port, part(char, 1), part(char, 0))

    def emit(self, char):
        """Send a ZSCII character to the selected table and to the port of its stream."""
        self.table(char)
        self.show(char)

    def tell(self, port, *values):
        """Write bytes to a host port."""
        for value in values:
            self.bus("write", const(port, 2), value, "port", base=Address("io", port))

    def ask(self, port, values):
        """Write a count and big-endian words to a host port."""
        self.tell(port, const(len(values), 1))
        for value in values:
            self.tell(port, part(value, 1), part(value, 0))

    def answer(self, port, size=2):
        """A big-endian value that the host gives on a port."""
        found = self.temp(size)
        for i in reversed(range(size)):
            self.bus(
                "read", const(port, 2), byte(found, i), "port", base=Address("io", port)
            )
        return found
