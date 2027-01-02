"""The object tree, attributes and property lists, with one list entry in each step."""

from typing import NamedTuple

from deity_informant_ir import Opcode as O

from ._decode import fresh
from ._ir import PHASE, X, const, part


class Fields(NamedTuple):
    """The entry size, the table's offset to object 1 and the offsets within an entry."""

    stride: int
    first: int
    parent: int
    sibling: int
    child: int
    properties: int


class Objects:
    """Addresses in the object table of the story's version."""

    def __init__(self, b):
        self.b = b
        self.small = b.version == 3
        self.fields = (
            Fields(9, 62, 4, 5, 6, 7) if self.small else Fields(14, 126, 6, 8, 10, 12)
        )
        self.table = b.header(0x0A)

    def entry(self, number, offset=0):
        """The address of a byte of an object's table entry."""
        b = self.b
        base = b.add(self.table, self.fields.first - self.fields.stride + offset)
        return b.add(base, b.mul(number, const(self.fields.stride)))

    def link(self, address):
        """The object number in a parent, sibling or child field."""
        b = self.b
        return b.zext(b.load(address), 2) if self.small else b.word(address)

    def set_link(self, address, value):
        """Write an object number to a parent, sibling or child field."""
        if self.small:
            self.b.store(address, part(value, 0))
        else:
            self.b.put_word(address, value)

    def first_property(self, number):
        """The address of an object's property table and of its first entry."""
        b = self.b
        start = b.word(self.entry(number, self.fields.properties))
        return start, b.add(b.add(start, 1), b.shift(b.zext(b.load(start), 2), 1))

    def size(self, at, before=False):
        """The number and data length of the entry at ``at``, and the length of its header.
        With ``before``, ``at`` is the last byte of the header."""
        b = self.b
        first = b.load(at)
        if self.small:
            return b.mask(first, 31), b.add(b.shift(first, -5), 1), const(1, 1)
        two = b.shift(first, -7)
        short = b.add(b.mask(b.shift(first, -6), 1), 1)
        second = first if before else b.load(b.select(two, b.add(at, 1), at))
        long = b.mask(second, 63)
        long = b.select(b.equal(long, const(0, 1)), const(64, 1), long)
        return b.mask(first, 63), b.select(two, long, short), b.add(two, 1)


def _attribute(b, ins, v):
    objects = Objects(b)
    address = b.add(objects.entry(v[0]), b.shift(v[1], -3))
    bit = b.op(O.INT_RIGHT, const(0x80, 1), b.mask(v[1], 7))
    value = b.load(address)
    if ins.name == "test_attr":
        return ins.jump(b, b.differs(b.op(O.INT_AND, value, bit), const(0, 1)))
    if ins.name == "set_attr":
        b.store(address, b.op(O.INT_OR, value, bit))
    else:
        b.store(address, b.op(O.INT_AND, value, b.op(O.INT_XOR, bit, 0xFF)))
    return None


def _relative(b, ins, v):
    objects = Objects(b)
    offset = {"get_sibling": objects.fields.sibling, "get_child": objects.fields.child}
    found = objects.link(
        objects.entry(v[0], offset.get(ins.name, objects.fields.parent))
    )
    if ins.name == "jin":
        return ins.jump(b, b.equal(found, v[1]))
    ins.result(b, found)
    if ins.name == "get_parent":
        return None
    return ins.jump(b, b.differs(found, const(0)))


def _length(b, ins, v):
    _, length, _ = Objects(b).size(b.add(v[0], -1), before=True)
    ins.result(b, b.mul(b.zext(length, 2), b.zext(b.differs(v[0], const(0)), 2)))


def _move(b, ins):
    """Unlink an object, one sibling in each step with the link to test in X, then place it."""
    first = fresh(b)
    v = ins.values(b, first)
    objects = Objects(b)
    moved = v[0]
    parent = objects.link(objects.entry(moved, objects.fields.parent))
    orphan = b.equal(parent, const(0))
    sibling = objects.entry(moved, objects.fields.sibling)
    link = b.select(
        first, b.select(orphan, sibling, objects.entry(parent, objects.fields.child)), X
    )
    current = objects.link(link)
    hit = b.join(b.equal(current, moved), orphan)
    b.move(X, objects.entry(current, objects.fields.sibling))
    b.move(PHASE, b.invert(hit))
    b.leave(b.invert(hit), b.pc)
    objects.set_link(link, objects.link(sibling))
    if ins.name == "remove_obj":
        objects.set_link(objects.entry(moved, objects.fields.parent), const(0))
        objects.set_link(sibling, const(0))
        return
    child = objects.entry(v[1], objects.fields.child)
    objects.set_link(sibling, objects.link(child))
    objects.set_link(child, moved)
    objects.set_link(objects.entry(moved, objects.fields.parent), v[1])


def _property(b, ins):
    """Search a property list, one entry in each step with its address in X."""
    first = fresh(b)
    v = ins.values(b, first)
    objects = Objects(b)
    wanted = v[1]
    at = b.select(first, objects.first_property(v[0])[1], X)
    number, length, head = objects.size(at)
    number = b.zext(number, 2)
    data = b.add(at, b.zext(head, 2))
    following = b.add(data, b.zext(length, 2))
    go = b.less(wanted, number)
    start = b.equal(wanted, const(0))
    if ins.name == "get_next_prop":
        go = b.both(go, b.invert(start))
    b.move(X, following)
    b.move(PHASE, go)
    b.leave(go, b.pc)
    found = b.equal(number, wanted)
    one = b.equal(length, const(1, 1))
    if ins.name == "get_next_prop":
        ins.result(b, b.zext(objects.size(b.select(start, at, following))[0], 2))
    elif ins.name == "get_prop_addr":
        ins.result(b, b.mul(data, b.zext(found, 2)))
    elif ins.name == "get_prop":
        default = b.add(b.add(objects.table, -2), b.shift(wanted, 1))
        address = b.select(found, data, default)
        one = b.both(one, found)
        high = b.load(address)
        low = b.load(b.select(one, address, b.add(address, 1)))
        word = b.join(b.shift(b.zext(high, 2), 8), b.zext(low, 2))
        ins.result(b, b.select(one, b.zext(high, 2), word))
    else:
        b.store(data, b.select(one, part(v[2], 0), part(v[2], 1)))
        b.store(b.select(one, data, b.add(data, 1)), part(v[2], 0))


PLAIN = {
    "test_attr": _attribute,
    "set_attr": _attribute,
    "clear_attr": _attribute,
    "get_parent": _relative,
    "get_sibling": _relative,
    "get_child": _relative,
    "jin": _relative,
    "get_prop_len": _length,
}
STEPPED = {
    "remove_obj": _move,
    "insert_obj": _move,
    "get_prop": _property,
    "get_prop_addr": _property,
    "get_next_prop": _property,
    "put_prop": _property,
}
