"""Call frames in the private stack: the return address, the caller's frame, how the result
is stored, the argument and local counts, then the locals and the evaluation stack."""

from deity_informant_ir import Op, Opcode as O

from ._ir import DEPTH, FP, FRAME, SP, const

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
        ins.result(b, const(0))
        return None
    if packed.space != "c":
        with b.when(b.equal(packed, const(0))):
            ins.result(b, const(0))
            b.leave()
    routine = unpack(b, packed)
    frame = b.op(O.COPY, SP)
    b.store(frame, const(b.fall, 4), "stack")
    b.store(b.add(frame, 4), FP, "stack")
    record = (ins.store or 0, int(ins.store is None), len(arguments))
    for i, value in enumerate(record):
        b.store(b.add(frame, 8 + i), const(value, 1), "stack")
    count = b.load(routine)
    b.store(b.add(frame, 11), count, "stack")
    for i in range(LOCALS):
        with b.when(b.less(const(i, 1), count)):
            if i < len(arguments):
                value = arguments[i]
            elif b.version < 5:
                value = b.word(b.add(routine, 1 + 2 * i))
            else:
                value = const(0)
            b.store(b.add(frame, FRAME + 2 * i), value, "stack")
    b.move(FP, frame)
    b.adjust(DEPTH, 1)
    size = b.shift(b.zext(count), 1)
    b.op(O.INT_ADD, b.add(frame, FRAME), size, dst=SP)
    saved = const(b.fall, 4)
    if b.version < 5:
        return Op(O.CALLIND, (b.add(b.add(routine, 1), size), saved))
    if routine.space != "c":
        return Op(O.CALLIND, (b.add(routine, 1), saved))
    return Op(O.CALL, (saved,), aux=routine.offset + 1)


def ret(b, value):
    """Close the frame at FP and give ``value`` to the variable its call named."""
    frame = b.op(O.COPY, FP)
    resume = b.word(frame, "stack", 4)
    b.move(FP, b.word(b.add(frame, 4), "stack", 4))
    variable = b.load(b.add(frame, 8), "stack")
    kept = b.equal(b.load(b.add(frame, 9), "stack"), const(0, 1))
    b.move(SP, frame)
    b.adjust(DEPTH, -1)
    with b.when(kept):
        top = b.equal(variable, const(0, 1))
        with b.when(top):
            b.push(value)
        with b.unless(top):
            b.store(b.slot(variable, SP), value)
    return Op(O.RETURN, (resume,))
