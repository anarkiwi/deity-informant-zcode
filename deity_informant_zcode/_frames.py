"""Call frames in the private stack: the return address, the caller's frame, how the result
is stored, the argument and local counts, then the locals and the evaluation stack."""

from deity_informant_ir import Op, Opcode as O

from ._ir import FP, FRAME, SP, const

LOCALS = 15


def unpack(b, packed, offset=0x28):
    """The byte address of a packed routine, or with ``offset`` 0x2A of a packed string."""
    scale = {3: 1, 8: 3}.get(b.version, 2)
    if packed.space == "c":
        address = const(packed.offset << scale, 4)
    else:
        address = b.shift(b.zext(packed), scale)
    if b.version in (6, 7):
        address = b.add(address, b.shift(b.zext(b.header(offset)), 3))
    return address


def enter(b, ins, values):
    """Open a frame for the routine that ``values`` starts with, unless it is 0."""
    packed, arguments = values[0], values[1:]
    if packed.space == "c" and not packed.offset:
        if ins.store is not None:
            b.write(ins.store, const(0))
        return None
    if packed.space != "c":
        none = b.equal(packed, const(0))
        if ins.store is not None:
            b.write(ins.store, const(0), none)
        b.leave(none)
    routine = unpack(b, packed)
    frame = b.op(O.COPY, SP)
    b.put_word(frame, const(b.fall, 4), "stack")
    b.put_word(b.at(frame, 4), FP, "stack")
    record = (ins.store or 0, int(ins.store is None), len(arguments))
    for i, value in enumerate(record):
        b.store(b.at(frame, 8 + i), const(value, 1), "stack")
    count = b.load(routine)
    b.store(b.at(frame, 11), count, "stack")
    for i in range(LOCALS):
        if i < len(arguments):
            value = arguments[i]
        elif b.version < 5:
            declared = b.less(const(i, 1), count)
            value = b.word(b.select(declared, b.at(routine, 1 + 2 * i), routine))
        else:
            value = const(0)
        b.put_word(b.at(frame, FRAME + 2 * i), value, "stack")
    b.move(FP, frame)
    size = b.shift(b.zext(count), 1)
    b.op(O.INT_ADD, b.at(frame, FRAME), size, dst=SP)
    if b.version < 5:
        return Op(O.BRANCHIND, (b.add(b.at(routine, 1), size),))
    if routine.space != "c":
        return Op(O.BRANCHIND, (b.at(routine, 1),))
    return Op(O.CALL, (const(b.fall, 4),), aux=routine.offset + 1)


def ret(b, value):
    """Close the frame at FP and give ``value`` to the variable its call named."""
    frame = b.op(O.COPY, FP)
    resume = b.word(frame, "stack", 4)
    b.move(FP, b.word(b.at(frame, 4), "stack", 4))
    variable = b.load(b.at(frame, 8), "stack")
    kept = b.equal(b.load(b.at(frame, 9), "stack"), const(0, 1))
    b.move(SP, frame)
    pushed = b.both(b.equal(variable, const(0, 1)), kept)
    b.put_word(b.guarded(kept, b.slot(variable, SP)), value)
    b.op(O.INT_ADD, SP, b.shift(b.zext(pushed), 1), dst=SP)
    return Op(O.RETURN, (resume,))
