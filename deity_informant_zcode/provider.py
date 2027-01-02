"""Decode Z-machine instructions and emit flat, byte-addressed instruction effects."""

from abc import abstractmethod

from deity_informant_ir import Instruction, Op, Opcode as O, Provider, Site, Value

from . import _input as lines, _objects as objects, _text as text
from ._decode import decode, fresh
from ._frames import enter, ret
from ._ir import (
    BYTES,
    DEPTH,
    FP,
    HOST,
    MOD,
    N,
    NAMES,
    PC,
    PHASE,
    REGISTER_BYTES,
    S3D,
    S3N,
    S3P,
    S3T,
    SP,
    TABLE_PORT,
    TEXT_PORT,
    WORDS,
    X,
    Y,
    Builder,
    const,
    part,
)

__all__ = ["BYTES", "NAMES", "TABLE_PORT", "TEXT_PORT", "VERSIONS", "WORDS"]
__all__ += ["Z3", "Z4", "Z5", "Z7", "Z8", "ZMachine"]

VERSIONS = (3, 4, 5, 7, 8)
_BINARY = {
    "add": O.INT_ADD,
    "sub": O.INT_SUB,
    "mul": O.INT_MULT,
    "or": O.INT_OR,
    "and": O.INT_AND,
}
_WAITS = frozenset("save restore save_undo restore_undo read_char".split())
_CALLS = frozenset(
    "call call_vs call_vs2 call_vn call_vn2 call_1s call_1n call_2s call_2n".split()
)


def _negate_if(b, value, flag):
    fill = b.sub(const(0, value.width), flag)
    return b.add(b.op(O.INT_XOR, value, fill), flag)


def _divide(b, dividend, divisor):
    """The signed quotient and remainder of words by restoring division."""
    signs = b.shift(dividend, -15), b.shift(divisor, -15)
    work = b.zext(_negate_if(b, dividend, signs[0]))
    step = b.op(O.INT_LEFT, b.zext(_negate_if(b, divisor, signs[1])), const(16, 1))
    for _ in range(16):
        work = b.op(O.INT_LEFT, work, const(1, 1))
        fits = b.zext(b.op(O.INT_LESSEQUAL, step, work))
        work = b.add(b.sub(work, b.mul(step, fits)), fits)
    quotient = Value(work.space, work.offset, 2, ())
    remainder = Value(work.space, work.offset + 2, 2, ())
    differ = b.op(O.INT_XOR, *signs)
    return _negate_if(b, quotient, differ), _negate_if(b, remainder, signs[0])


def _shift(b, value, places, arithmetic):
    shifted = b.temp(2)
    b.move(shifted, b.op(O.INT_LEFT, value, places))
    with b.when(b.less(const(0x7FFF), places)):
        count = b.temp(2)
        b.move(count, b.sub(const(0), places))
        if arithmetic:
            with b.when(b.less(const(15), count)):
                b.move(count, const(15))
            value = b.op(O.INT_XOR, value, 0x8000)
            sign = b.op(O.INT_RIGHT, const(0x8000), count)
            b.move(shifted, b.sub(b.op(O.INT_RIGHT, value, count), sign))
        else:
            b.move(shifted, b.op(O.INT_RIGHT, value, count))
    return shifted


def _compare(b, ins, v):
    name = ins.name
    if name == "je":
        return (
            b.join(*(b.equal(v[0], other) for other in v[1:])) if v[1:] else const(0, 1)
        )
    if name == "jz":
        return b.equal(v[0], const(0))
    if name == "test":
        return b.equal(b.op(O.INT_AND, v[0], v[1]), v[1])
    return b.signed_less(*(v if name == "jl" else v[::-1]))


def _reference(b, number):
    """The place of the variable that an operand names, with the stack top left in place."""
    top = b.add(SP, -2)
    if number.space != "c":
        return b.slot(number, top)
    return b.place(number.offset & 255) if number.offset & 255 else top


def _variable(b, ins, v):
    """Instructions whose first operand names a variable."""
    name = ins.name
    pulled = b.pop() if name == "pull" else None
    place = _reference(b, v[0])
    if name == "load":
        ins.result(b, b.word(place))
        return None
    if name in ("store", "pull"):
        b.store(place, pulled or v[1])
        return None
    value = b.add(b.word(place), 1 if name.startswith("inc") else -1)
    b.store(place, value)
    if name == "inc_chk":
        return ins.jump(b, b.signed_less(v[1], value))
    if name == "dec_chk":
        return ins.jump(b, b.signed_less(value, v[1]))
    return None


def _memory(b, ins, v):
    scale = int(ins.name.endswith("w"))
    address = b.add(v[0], b.shift(v[1], scale))
    if ins.name == "loadw":
        ins.result(b, b.word(address))
    elif ins.name == "loadb":
        ins.result(b, b.zext(b.load(address), 2))
    elif ins.name == "storew":
        b.store(address, v[2])
    else:
        b.store(address, part(v[2], 0))


def _stream(b, ins, v):
    """Select a memory table and the transcript flag in the machine, and tell the host of
    the other streams."""
    if len(v) > 1:
        with b.when(b.equal(v[0], const(3))):
            b.store(S3P, S3T, "stack")
            b.store(b.add(S3P, 2), S3N, "stack")
            b.adjust(S3P, 4)
            b.move(S3T, v[1])
            b.move(S3N, const(0))
            b.adjust(S3D, 1)
            b.leave()
    with b.when(b.equal(v[0], const(-3))):
        with b.when(b.differs(S3D, const(0, 1))):
            b.store(S3T, S3N)
            b.adjust(S3P, -4)
            b.move(S3T, b.word(S3P, "stack"))
            b.move(S3N, b.word(b.add(S3P, 2), "stack"))
            b.adjust(S3D, -1)
        b.leave()
    for number, bit in ((2, 1), (-2, 0)):
        with b.when(b.equal(v[0], const(number))):
            flags = b.mask(b.load(const(0x11)), 0xFE)
            b.store(const(0x11), b.op(O.INT_OR, flags, bit))
    b.ask(ins.number, v)


def _wait(b, ins):
    """Ask the host and stop for it. The host answers when it resumes the instruction, in the
    state it has then."""
    with b.phase(0):
        b.ask(ins.number, ins.values(b))
        b.move(PHASE, const(1, 1))
        b.wait()
    b.move(PHASE, const(0, 1))
    answer = b.answer(ins.number)
    ins.result(b, answer)
    return ins.jump(b, b.differs(answer, const(0))) if ins.branch else None


def _stop(b, ins):
    """Ask the host and stop for good, or for the state it starts again from."""
    b.ask(ins.number, ())
    b.move(PC, const(b.pc, 4))
    return Op(O.BRANCH, (), aux=HOST)


def _host(b, ins, v):
    """Output, and instructions that the host carries out: operands to the instruction's port,
    any result from it."""
    if ins.name in ("print_char", "new_line"):
        b.emit(v[0] if v else const(13))
        return None
    if ins.name == "output_stream":
        _stream(b, ins, v)
        return None
    b.ask(ins.number, v)
    if ins.name == "get_cursor":
        for i in range(2):
            b.store(b.add(v[0], 2 * i), b.answer(ins.number))
        return None
    if ins.store is None and ins.branch is None:
        return None
    answer = b.answer(ins.number)
    ins.result(b, answer)
    return ins.jump(b, b.differs(answer, const(0))) if ins.branch else None


def _scan(b, ins):
    """One entry of scan_table in each step, with its place in X and the count left in Y."""
    first = fresh(b)
    v = ins.latched(b, first)
    form = v[3] if len(v) > 3 else const(0x82)
    with b.when(first):
        b.move(X, v[1])
        b.move(Y, v[2])
        b.move(PHASE, const(1, 1))
    found = b.zero()
    with b.when(b.differs(Y, const(0))):
        entry = b.zero(2)
        wide = b.less(const(0x7F), form)
        with b.when(wide):
            b.move(entry, b.word(X))
        with b.unless(wide):
            b.move(entry, b.load(X))
        b.move(found, b.equal(entry, v[0]))
        with b.unless(found):
            b.op(O.INT_ADD, X, b.mask(form, 0x7F), dst=X)
            b.adjust(Y, -1)
            b.again()
    b.move(PHASE, const(0, 1))
    ins.result(b, b.mul(X, b.zext(found, 2)))
    return ins.jump(b, found)


def _copy(b, ins):
    """One byte of copy_table in each step, with the count done in X."""
    first = fresh(b)
    v = ins.latched(b, first)
    source, target, size = (v[i] for i in range(3))
    with b.when(first):
        b.move(X, const(0))
        b.move(PHASE, const(1, 1))
    forward = b.less(const(0x7FFF), size)
    length = b.temp(2)
    b.move(length, size)
    with b.when(forward):
        b.move(length, b.sub(const(0), size))
    with b.when(b.less(X, length)):
        clear = b.equal(target, const(0))
        with b.when(clear):
            b.store(b.add(source, X), const(0, 1))
        with b.unless(clear):
            index = b.temp(2)
            b.move(index, X)
            with b.unless(b.join(forward, b.op(O.INT_LESSEQUAL, target, source))):
                b.move(index, b.sub(b.add(length, -1), X))
            b.store(b.add(target, index), b.load(b.add(source, index)))
        b.adjust(X, 1)
        b.again()
    b.move(PHASE, const(0, 1))


def _number(b, v):
    """The sign and the decimal digits of print_num."""
    value, started = b.temp(2), b.zero()
    b.move(value, v[0])
    with b.when(b.less(const(0x7FFF), value)):
        b.emit(const(45))
        b.move(value, b.sub(const(0), value))
    for power in (10000, 1000, 100, 10, 1):
        digit = const(0)
        for i in range(1, min(9, 0xFFFF // power) + 1):
            digit = b.add(
                digit, b.zext(b.op(O.INT_LESSEQUAL, const(power * i), value), 2)
            )
        b.move(value, b.sub(value, b.mul(digit, const(power))))
        b.move(
            started, b.join(started, b.differs(digit, const(0)), const(power == 1, 1))
        )
        with b.when(started):
            b.emit(b.add(digit, 48))


def _table(b, ins):
    """One character or row of print_table in each step, with the place in X, the characters
    left in the row in Y and the rows begun in N."""
    first = fresh(b)
    v = ins.latched(b, first)
    with b.when(first):
        b.move(X, v[0])
        b.move(Y, const(0))
        b.move(N, const(0))
        b.move(PHASE, const(1, 1))
    with b.when(b.differs(Y, const(0))):
        b.emit(b.zext(b.load(X), 2))
        b.adjust(X, 1)
        b.adjust(Y, -1)
        b.again()
    with b.when(b.less(N, v[2] if len(v) > 2 else const(1))):
        later = b.differs(N, const(0))
        stored = b.both(later, b.differs(S3D, const(0, 1)))
        with b.when(stored):
            b.table(const(13))
        with b.unless(stored):
            b.ask(ins.number, (N,))
        if len(v) > 3:
            with b.when(later):
                b.op(O.INT_ADD, X, v[3], dst=X)
        b.adjust(N, 1)
        b.move(Y, v[1])
        b.again()
    b.move(PHASE, const(0, 1))


def _throw(b, ins):
    """Leave one frame in each step until the one that caught is current, then return from
    it."""
    first = fresh(b)
    value, token = ins.latched(b, first)[:2]
    b.move(PHASE, const(1, 1))
    with b.when(b.differs(b.add(DEPTH, 1), token)):
        b.move(FP, b.word(b.add(FP, 4), "stack", 4))
        b.adjust(DEPTH, -1)
        b.again()
    b.move(PHASE, const(0, 1))
    return ret(b, value)


def _frame(b, ins, v):
    name = ins.name
    if name == "check_arg_count":
        return ins.jump(
            b, b.op(O.INT_LESSEQUAL, v[0], b.zext(b.load(b.add(FP, 10), "stack"), 2))
        )
    if name == "catch":
        ins.result(b, b.add(DEPTH, 1))
        return None
    if name == "ret_popped":
        return ret(b, b.pop())
    return ret(b, v[0] if name == "ret" else const(int(name == "rtrue")))


def _jump(b, v):
    if v[0].space == "c":
        return Op(O.BRANCH, (), aux=(b.fall + (v[0].offset ^ 0x8000) - 0x8002) % MOD)
    return Op(
        O.BRANCHIND, (b.add(b.zext(b.op(O.INT_XOR, v[0], 0x8000)), b.fall - 0x8002),)
    )


def _simple(b, ins, v):
    name = ins.name
    if name in _BINARY:
        ins.result(b, b.op(_BINARY[name], v[0], v[1]))
    elif name == "not":
        ins.result(b, b.op(O.INT_XOR, v[0], 0xFFFF))
    elif name in ("div", "mod"):
        ins.result(b, _divide(b, v[0], v[1])[name == "mod"])
    elif name in ("log_shift", "art_shift"):
        ins.result(b, _shift(b, v[0], v[1], name == "art_shift"))
    elif name in ("je", "jl", "jg", "jz", "test"):
        return ins.jump(b, _compare(b, ins, v))
    elif name == "piracy":
        return ins.jump(b, const(1, 1))
    elif name == "jump":
        return _jump(b, v)
    elif name in ("loadw", "loadb", "storew", "storeb"):
        _memory(b, ins, v)
    elif name == "push":
        b.push(v[0])
    elif name == "pop":
        b.adjust(SP, -2)
    elif name == "print_num":
        _number(b, v)
    elif name != "nop":
        return _host(b, ins, v)
    return None


_STEPPED = {
    "scan_table": _scan,
    "copy_table": _copy,
    "print_table": _table,
    "throw": _throw,
    "quit": _stop,
    "restart": _stop,
    **dict.fromkeys(_WAITS, _wait),
    **objects.STEPPED,
    **text.STEPPED,
    **lines.STEPPED,
}
_VARIABLE = frozenset("inc dec inc_chk dec_chk load store pull".split())
_FRAME = frozenset("ret rtrue rfalse ret_popped check_arg_count catch".split())


def _lift(b, ins):
    if ins.name in _STEPPED:
        return _STEPPED[ins.name](b, ins)
    v = ins.values(b)
    if ins.name in _CALLS:
        return enter(b, ins, v)
    if ins.name in _VARIABLE:
        return _variable(b, ins, v)
    if ins.name in _FRAME:
        return _frame(b, ins, v)
    if ins.name in objects.PLAIN:
        return objects.PLAIN[ins.name](b, ins, v)
    return _simple(b, ins, v)


class ZMachine(Provider):
    """The instruction set of one Z-machine version. ``ZMachine.of(version)`` is its class."""

    name = "zcode"
    address_bits = 24
    register_bytes = REGISTER_BYTES
    fetch_bytes = 2 + 2 + 2 * 8 + 1 + 2
    version = 0

    @classmethod
    def of(cls, version: int) -> type["ZMachine"]:
        """The provider class of a version."""
        found = {kind.version: kind for kind in cls.__subclasses__()}
        if version not in found:
            raise ValueError(f"unsupported Z-machine version {version}")
        return found[version]

    @staticmethod
    @abstractmethod
    def effects(site: Site, data: bytes) -> Instruction:
        """Consume exactly one instruction from the beginning of data."""


def _effects(version, site, data):
    if not 0 <= site.pc.offset < MOD:
        raise ValueError("PC outside Z-machine address space")
    b = Builder(site, data, version)
    try:
        return b.finish(_lift(b, decode(b)))
    except IndexError as error:
        raise ValueError("missing operand") from error


def _provider(number):
    class Version(ZMachine):
        """The instruction set of one version."""

        name = f"zcode{number}"
        version = number

        @staticmethod
        def effects(site: Site, data: bytes) -> Instruction:
            return _effects(number, site, data)

    Version.__name__ = Version.__qualname__ = f"Z{number}"
    return Version


Z3, Z4, Z5, Z7, Z8 = map(_provider, VERSIONS)
