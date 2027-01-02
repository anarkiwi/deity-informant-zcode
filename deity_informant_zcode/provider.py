"""Decode Z-machine instructions and emit flat, byte-addressed instruction effects."""

from abc import abstractmethod

from deity_informant_ir import Instruction, Op, Opcode as O, Provider, Site, Value

from . import _objects as objects, _text as text
from ._decode import TEXT_LIMIT, decode, fresh
from ._frames import enter, ret
from ._ir import (
    BYTES,
    FP,
    MOD,
    NAMES,
    PHASE,
    REGISTER_BYTES,
    S3D,
    S3N,
    S3P,
    S3T,
    SB,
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
_HOST = frozenset(
    "show_status legacy_status verify split_window set_window erase_window erase_line"
    " set_cursor get_cursor set_text_style buffer_mode input_stream sound_effect read_char"
    " set_colour set_font save restore save_undo restore_undo print_unicode check_unicode"
    " set_true_colour random".split()
)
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
    left = b.op(O.INT_LEFT, value, places)
    count = b.sub(const(0), places)
    if arithmetic:
        count = b.select(b.less(const(15), count), const(15), count)
        value = b.op(O.INT_XOR, value, 0x8000)
        right = b.sub(
            b.op(O.INT_RIGHT, value, count), b.op(O.INT_RIGHT, const(0x8000), count)
        )
    else:
        right = b.op(O.INT_RIGHT, value, count)
    return b.select(b.less(const(0x7FFF), places), right, left)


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
        b.put_word(place, pulled or v[1])
        return None
    value = b.add(b.word(place), 1 if name.startswith("inc") else -1)
    b.put_word(place, value)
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
        b.put_word(address, v[2])
    else:
        b.store(address, part(v[2], 0))


def _stream(b, ins, v):
    """Select a memory table in the machine and any other stream in the host."""
    opened, closed = b.equal(v[0], const(3)), b.equal(v[0], const(-3))
    if len(v) > 1:
        record = b.guarded(opened, S3P)
        b.put_word(record, S3T, "stack")
        b.put_word(b.at(record, 2), S3N, "stack")
        b.op(O.INT_ADD, S3P, b.shift(b.zext(opened), 2), dst=S3P)
        b.move(S3T, b.select(opened, v[1], S3T))
        b.move(S3N, b.select(opened, const(0), S3N))
        b.op(O.INT_ADD, S3D, opened, dst=S3D)
    b.put_word(b.guarded(closed, S3T), S3N)
    b.op(O.INT_SUB, S3P, b.shift(b.zext(closed), 2), dst=S3P)
    record = b.guarded(closed, S3P)
    b.move(S3T, b.select(closed, b.word(record, "stack"), S3T))
    b.move(S3N, b.select(closed, b.word(b.at(record, 2), "stack"), S3N))
    b.op(O.INT_SUB, S3D, closed, dst=S3D)
    b.leave(b.join(opened, closed))
    b.host(ins.number, v)


def _host(b, ins, v):
    """Output, and instructions that the host carries out: operands to the instruction's port,
    any result from it."""
    if ins.name in ("print_char", "new_line"):
        b.emit(v[0] if v else const(13))
        return None
    if ins.name == "output_stream":
        _stream(b, ins, v)
        return None
    if ins.name == "quit":
        b.host(ins.number, ())
        return Op(O.BRANCH, (), aux=0)
    if ins.name not in _HOST:
        raise NotImplementedError(f"unsupported Z-machine instruction {ins.name}")
    if ins.name == "get_cursor":
        for i, answer in enumerate(b.host(ins.number, v, 2)):
            b.put_word(b.add(v[0], 2 * i), answer)
        return None
    answered = ins.store is not None or ins.branch is not None
    for answer in b.host(ins.number, v, int(answered)):
        ins.result(b, answer)
        if ins.branch:
            return ins.jump(b, b.differs(answer, const(0)))
    return None


def _scan(b, ins):
    """One entry of scan_table in each step, with its place in X and the count left in Y."""
    first = fresh(b)
    v = ins.values(b, first)
    form = v[3] if len(v) > 3 else const(0x82)
    place = b.select(first, v[1], X)
    left = b.select(first, v[2], Y)
    more = b.differs(left, const(0))
    wide = b.less(const(0x7F), form)
    at = b.guarded(more, place)
    high, low = b.load(at), b.load(b.guarded(b.both(more, wide), b.add(place, 1)))
    entry = b.select(
        wide, b.join(b.shift(b.zext(high, 2), 8), b.zext(low, 2)), b.zext(high, 2)
    )
    found = b.both(more, b.equal(entry, v[0]))
    go = b.both(more, b.invert(found))
    b.move(X, b.add(place, b.mask(form, 0x7F)))
    b.move(Y, b.add(left, -1))
    b.move(PHASE, go)
    b.leave(go, b.pc)
    ins.result(b, b.mul(place, b.zext(found, 2)))
    return ins.jump(b, found)


def _copy(b, ins):
    """One byte of copy_table in each step, with the count done in X."""
    first = fresh(b)
    source, target, size = ins.values(b, first)[:3]
    done = b.mul(X, b.zext(b.invert(first), 2))
    forward = b.less(const(0x7FFF), size)
    length = b.select(forward, b.sub(const(0), size), size)
    clear = b.equal(target, const(0))
    ahead = b.join(forward, clear, b.op(O.INT_LESSEQUAL, target, source))
    index = b.select(ahead, done, b.sub(b.add(length, -1), done))
    more = b.less(done, length)
    value = b.load(b.guarded(b.both(more, b.invert(clear)), b.add(source, index)))
    value = b.mul(value, b.invert(clear))
    b.store(b.guarded(more, b.add(b.select(clear, source, target), index)), value)
    b.move(X, b.add(done, 1))
    b.move(PHASE, more)
    b.leave(more, b.pc)


def _number(b, ins):
    """One character of print_num in each step: the sign, then a decimal digit."""
    first = fresh(b)
    value = ins.values(b, first)[0]
    negative = b.both(first, b.less(const(0x7FFF), value))
    magnitude = b.select(negative, b.sub(const(0), value), value)
    rest = b.select(first, magnitude, X)
    place = b.mul(b.mask(Y, 0xFF), b.zext(b.invert(first), 2))
    divisor = const(0)
    for i, power in enumerate((10000, 1000, 100, 10, 1)):
        divisor = b.add(
            divisor, b.mul(const(power), b.zext(b.equal(place, const(i)), 2))
        )
    digit = const(0)
    for i in range(1, 10):
        reached = b.op(O.INT_LESSEQUAL, b.mul(b.zext(divisor), const(i, 4)), rest)
        digit = b.add(digit, b.zext(reached, 2))
    last = b.equal(place, const(4))
    started = b.differs(b.mask(Y, 0x100), const(0))
    shown = b.join(
        negative, b.differs(digit, const(0)), b.both(started, b.invert(first)), last
    )
    char = b.select(negative, const(45), b.add(digit, 48))
    digit = b.mul(digit, b.zext(b.invert(negative), 2))
    b.move(X, b.sub(rest, b.mul(digit, divisor)))
    step = b.zext(b.invert(negative), 2)
    b.move(Y, b.join(b.add(place, step), b.shift(b.zext(b.both(shown, step), 2), 8)))
    done = b.both(last, b.invert(negative))
    b.move(PHASE, b.invert(done))
    b.table(char, shown)
    b.leave(b.invert(shown), b.pc)
    b.show(char)
    b.leave(b.invert(done), b.pc)


def _frame(b, ins, v):
    name = ins.name
    if name == "check_arg_count":
        return ins.jump(
            b, b.op(O.INT_LESSEQUAL, v[0], b.zext(b.load(b.add(FP, 10), "stack"), 2))
        )
    if name == "catch":
        ins.result(b, Value("u", b.sub(FP, SB).offset, 2, ()))
        return None
    if name == "throw":
        b.move(FP, b.add(SB, b.zext(v[1])))
        return ret(b, v[0])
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
    elif name != "nop":
        return _host(b, ins, v)
    return None


_STEPPED = {
    "scan_table": _scan,
    "copy_table": _copy,
    "print_num": _number,
    **objects.STEPPED,
    **text.STEPPED,
}
_VARIABLE = frozenset("inc dec inc_chk dec_chk load store pull".split())
_FRAME = frozenset("ret rtrue rfalse ret_popped check_arg_count catch throw".split())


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
    fetch_bytes = TEXT_LIMIT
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
    return b.finish(_lift(b, decode(b)))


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
