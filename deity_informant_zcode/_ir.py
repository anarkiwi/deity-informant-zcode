"""Z-machine registers, frames, variables and IR emission over byte-addressed memory."""

from deity_informant_ir import Address, Op, Opcode as O, Value
from deity_informant_ir import provider

MOD = 1 << 24
FRAME = 12
NAMES = ("sp", "fp", "sb", "s3p", "tp", "rp")
SP, FP, SB, S3P, TP, RP = (Value("r", 4 * i, 4, ()) for i in range(len(NAMES)))
WORDS = ("s3t", "s3n", "a0", "a1", "a2", "a3", "x", "y")
S3T, S3N, A0, A1, A2, A3, X, Y = (
    Value("r", 4 * len(NAMES) + 2 * i, 2, ()) for i in range(len(WORDS))
)
LATCHES = (A0, A1, A2, A3)
BYTES = ("s3d", "phase", "tk", "ts", "md", "th", "rk", "ta")
S3D, PHASE, TK, TS, MD, TH, RK, TA = (
    Value("r", 4 * len(NAMES) + 2 * len(WORDS) + i, 1, ()) for i in range(len(BYTES))
)
REGISTER_BYTES = 4 * len(NAMES) + 2 * len(WORDS) + len(BYTES)
TEXT_PORT = 0
TABLE_PORT = 3
TEXT = Address("io", TEXT_PORT)


def byte(value, index=0):
    """One byte of a register or temporary, counted from its least significant."""
    return Value(value.space, value.offset + index, 1, ())


def const(value, width=2):
    """A constant, by default a word."""
    return provider.const(value, width)


def part(value, index):
    """A byte of a value, counted from its least significant."""
    if value.space == "c":
        return const(value.offset >> (8 * index), 1)
    return byte(value, index)


class Verbs(provider.Builder):
    """Integer operations and conditional exits of one instruction."""

    address_bits = 24
    pointer_bytes = 4

    def __init__(self, site, data, version):
        super().__init__(site, data)
        self.version = version
        self.pc = site.pc.offset

    def wide(self, opcode, left, right, width):
        """An operation whose result has ``width`` bytes, by default those of ``left``."""
        return self.op(opcode, left, right, dst=self.temp(width) if width else None)

    def move(self, dst, src):
        self.op(O.COPY if src.width >= dst.width else O.INT_ZEXT, src, dst=dst)

    def zext(self, value, width=4):
        """A value widened with zeros, by default to an address."""
        if value.space == "c":
            return const(value.offset, width)
        if value.width == width:
            return value
        return self.op(O.INT_ZEXT, value, dst=self.temp(width))

    def add(self, left, right, width=None):
        """A sum, as wide as ``left`` unless ``width`` is given."""
        return self.wide(O.INT_ADD, left, right, width)

    def sub(self, left, right):
        """A difference as wide as ``left``."""
        return self.op(O.INT_SUB, left, right)

    def mul(self, left, right, width=None):
        """A product, as wide as ``left`` unless ``width`` is given."""
        return self.wide(O.INT_MULT, left, right, width)

    def both(self, first, *rest):
        """The bitwise and of all values."""
        for value in rest:
            first = self.op(O.INT_AND, first, value)
        return first

    def equal(self, left, right):
        """A one-byte flag: the values are equal."""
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

    def select(self, flag, yes, no):
        """``yes`` where the one-byte ``flag`` is 1, else ``no``."""
        width = max(yes.width, no.width)
        return self.add(no, self.mul(self.sub(self.zext(yes, width), no), flag), width)

    def adjust(self, value, delta):
        """Add a constant to a register."""
        self.op(O.INT_ADD, value, delta, dst=value)

    def leave(self, flag, target=None):
        """Leave for ``target``, by default the next instruction, where ``flag`` is set."""
        self.ops.append(
            Op(O.CBRANCH, (flag,), aux=self.fall if target is None else target)
        )


class Memory(Verbs):
    """Big-endian memory, with conditional effects as selected addresses.

    An access that does not apply uses the free stack word at SP.
    """

    def at(self, address, index):
        """An address ``index`` bytes on."""
        if not index:
            return address
        if address.space == "c":
            return const(address.offset + index, address.width)
        return self.add(address, index)

    def load(self, address, role="data"):
        """One byte of memory."""
        value = self.temp()
        self.bus("read", address, value, role)
        return value

    def store(self, address, value, role="data"):
        """Write one byte of memory."""
        self.bus("write", address, value, role)

    def transfer(self, direction, address, value, role):
        """Read or write a value big-endian, a byte at a time."""
        for i in range(value.width):
            self.bus(
                direction, self.at(address, i), part(value, value.width - 1 - i), role
            )

    def word(self, address, role="data", size=2):
        """A big-endian value of ``size`` bytes."""
        value = self.temp(size)
        self.transfer("read", address, value, role)
        return value

    def put_word(self, address, value, role="data"):
        """Write a value big-endian."""
        self.transfer("write", address, value, role)

    def header(self, offset):
        """A word of the story header."""
        return self.word(const(offset, 2))

    def guarded(self, flag, address):
        """``address`` where ``flag`` is set, else the free stack word."""
        return self.select(flag, address, SP)


class Builder(Memory):
    """The stack, variables, text output and host ports of one instruction."""

    def pop(self, flag=None):
        """Read the top of the stack, and remove it unless ``flag`` is 0."""
        if flag is None:
            self.adjust(SP, -2)
        else:
            self.op(O.INT_SUB, SP, self.shift(self.zext(flag), 1), dst=SP)
        return self.word(SP, "stack")

    def push(self, value, flag=None):
        """Write the free stack word, and keep it unless ``flag`` is 0."""
        self.put_word(SP, value, "stack")
        if flag is None:
            self.adjust(SP, 2)
        else:
            self.op(O.INT_ADD, SP, self.shift(self.zext(flag), 1), dst=SP)

    def local(self, number):
        """The address of a local variable, 1 to 15."""
        return self.add(FP, FRAME + 2 * (number - 1))

    def global_(self, number):
        """The address of a global variable, 16 to 255."""
        return self.add(self.header(0x0C), 2 * (number - 16))

    def place(self, number):
        """The address of a local or global variable."""
        return self.local(number) if number < 16 else self.global_(number)

    def read(self, number, flag=None):
        """A variable by its number. With ``flag``, a stack read only pops where it is set."""
        if number == 0:
            return self.pop(flag)
        return self.word(self.place(number), "stack" if number < 16 else "data")

    def write(self, number, value, flag=None):
        """Assign a variable by its number, only where ``flag`` is set if there is one."""
        if number == 0:
            self.push(value, flag)
            return
        address = self.place(number)
        if flag is not None:
            address = self.guarded(flag, address)
        self.put_word(address, value, "stack" if number < 16 else "data")

    def slot(self, number, top):
        """The address of the variable that the value ``number`` names, with ``top`` for 0."""
        low = byte(number) if number.space != "c" else const(number.offset, 1)
        wide = self.zext(low, 2)
        local = self.add(self.add(FP, FRAME - 2), self.shift(self.zext(low), 1))
        shared = self.add(self.sub(self.header(0x0C), const(32)), self.shift(wide, 1))
        chosen = self.select(self.less(low, const(16, 1)), local, shared)
        return self.select(self.equal(low, const(0, 1)), top, chosen)

    def table(self, char, shown=None):
        """Store a ZSCII character in the selected memory table, if ``shown`` is set."""
        on = self.differs(S3D, const(0, 1))
        hit = on if shown is None else self.both(on, shown)
        place = self.add(self.add(S3T, 2), S3N)
        self.store(self.guarded(hit, place), part(char, 0))
        self.op(O.INT_ADD, S3N, self.zext(hit, 2), dst=S3N)

    def show(self, char):
        """Send a ZSCII character to the port of the stream it goes to."""
        on = self.differs(S3D, const(0, 1))
        port = self.mul(self.zext(on, 2), const(TABLE_PORT))
        for i in (1, 0):
            self.bus("write", port, part(char, i), "port", base=TEXT, index=port)

    def emit(self, char):
        """Send a ZSCII character to the selected table and to the port of its stream."""
        self.table(char)
        self.show(char)

    def host(self, port, values, answers=0):
        """Write a count and big-endian words to a host port and read its answers."""
        where, base = const(port, 2), Address("io", port)
        self.bus("write", where, const(len(values), 1), "port", base=base)
        for value in values:
            for i in (1, 0):
                self.bus("write", where, part(value, i), "port", base=base)
        found = [self.temp(2) for _ in range(answers)]
        for answer in found:
            for i in (1, 0):
                self.bus("read", where, byte(answer, i), "port", base=base)
        return found
