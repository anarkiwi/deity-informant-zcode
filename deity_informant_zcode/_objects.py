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
            self.b.store(address, value)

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
        length = b.temp(1)
        b.move(length, b.add(b.mask(b.shift(first, -6), 1), 1))
        with b.when(two):
            second = first if before else b.load(b.add(at, 1))
            b.move(length, b.add(b.mask(b.add(second, -1), 63), 1))
        return b.mask(first, 63), length, b.add(two, 1)


def _attribute(b, ins, v):
    """An attribute of an object. Object 0 and attributes past the last have none."""
    objects = Objects(b)
    known = b.both(
        b.differs(v[0], const(0)), b.less(v[1], const(32 if objects.small else 48))
    )
    found = b.zero()
    with b.when(known):
        address = b.add(objects.entry(v[0]), b.shift(v[1], -3))
        bit = b.op(O.INT_RIGHT, const(0x80, 1), b.mask(v[1], 7))
        value = b.load(address)
        if ins.name == "test_attr":
            b.move(found, b.differs(b.op(O.INT_AND, value, bit), const(0, 1)))
        elif ins.name == "set_attr":
            b.store(address, b.op(O.INT_OR, value, bit))
        else:
            b.store(address, b.op(O.INT_AND, value, b.op(O.INT_XOR, bit, 0xFF)))
    return ins.jump(b, found) if ins.name == "test_attr" else None


def _relative(b, ins, v):
    """A relative of an object, which is 0 for object 0."""
    objects = Objects(b)
    offset = {"get_sibling": objects.fields.sibling, "get_child": objects.fields.child}
    found = b.zero(2)
    with b.when(b.differs(v[0], const(0))):
        field = objects.entry(v[0], offset.get(ins.name, objects.fields.parent))
        b.move(found, objects.link(field))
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
    v = ins.latched(b, first)
    objects = Objects(b)
    moved = v[0]
    with b.when(b.join(*(b.equal(value, const(0)) for value in v))):
        b.leave()
    sibling = objects.entry(moved, objects.fields.sibling)
    parent = objects.link(objects.entry(moved, objects.fields.parent))
    with b.when(first):
        b.move(X, objects.entry(parent, objects.fields.child))
        b.move(PHASE, const(1, 1))
    with b.when(b.differs(parent, const(0))):
        current = objects.link(X)
        with b.when(b.differs(current, moved)):
            b.move(X, objects.entry(current, objects.fields.sibling))
            b.again()
        objects.set_link(X, objects.link(sibling))
    b.move(PHASE, const(0, 1))
    if ins.name == "remove_obj":
        objects.set_link(objects.entry(moved, objects.fields.parent), const(0))
        objects.set_link(sibling, const(0))
        return
    child = objects.entry(v[1], objects.fields.child)
    objects.set_link(sibling, objects.link(child))
    objects.set_link(child, moved)
    objects.set_link(objects.entry(moved, objects.fields.parent), v[1])


def _get(b, found, default, data, length):
    """The value of a property, or its default where the object has none."""
    value = b.zero(2)
    with b.unless(found):
        b.move(value, b.word(default))
    with b.when(found):
        one = b.equal(length, const(1, 1))
        with b.when(one):
            b.move(value, b.load(data))
        with b.unless(one):
            b.move(value, b.word(data))
    return value


def _put(b, value, data, length):
    one = b.equal(length, const(1, 1))
    with b.when(one):
        b.store(data, part(value, 0))
    with b.unless(one):
        b.store(data, value)


def _property(b, ins):
    """Search a property list, one entry in each step with its address in X."""
    first = fresh(b)
    v = ins.latched(b, first)
    objects = Objects(b)
    wanted = v[1]
    if ins.name == "put_prop":
        with b.when(b.equal(v[0], const(0))):
            b.leave()
    with b.when(first):
        b.move(X, objects.first_property(v[0])[1])
        b.move(PHASE, const(1, 1))
    number, length, head = objects.size(X)
    number = b.zext(number, 2)
    data = b.add(X, b.zext(head, 2))
    following = b.add(data, b.zext(length, 2))
    go = b.less(wanted, number)
    start = b.equal(wanted, const(0))
    if ins.name == "get_next_prop":
        go = b.both(go, b.invert(start))
    with b.when(go):
        b.move(X, following)
        b.again()
    b.move(PHASE, const(0, 1))
    found = b.equal(number, wanted)
    if ins.name == "get_next_prop":
        next_ = b.temp(2)
        b.move(next_, number)
        with b.unless(start):
            b.move(next_, objects.size(following)[0])
        ins.result(b, next_)
    elif ins.name == "get_prop_addr":
        ins.result(b, b.mul(data, b.zext(found, 2)))
    elif ins.name == "get_prop":
        default = b.add(b.add(objects.table, -2), b.shift(wanted, 1))
        ins.result(b, _get(b, found, default, data, length))
    else:
        _put(b, v[2], data, length)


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
