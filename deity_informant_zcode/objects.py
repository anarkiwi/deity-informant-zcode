"""Versioned object layouts lowered to ordinary MLIR control flow and RAM."""

from .builder import Builder

LINKS = ("parent", "sibling", "child")
FIELDS = (
    *LINKS,
    "attr",
    "setattr",
    "remove",
    "insert",
    "prop",
    "propaddr",
    "propnext",
    "proplen",
    "setprop",
)


class Objects(Builder):
    """Lower object tree, attribute and property operations for the story's version."""

    def __init__(self, layout):
        super().__init__(layout)
        self.small = layout["version"] == 3
        self.stride, self.flags, self.width = (9, 4, 1) if self.small else (14, 6, 2)
        self.base = layout["objects"] + (62 if self.small else 126) - self.stride

    def entry(self, obj, offset):
        """Return the address of a byte offset within an object's table entry."""
        return self.add(
            self.binary("muli", obj, self.stride), (self.base + offset) & 65535
        )

    def link(self, obj, name):
        """Return the address of an object's parent, sibling or child field."""
        return self.entry(obj, self.flags + self.width * LINKS.index(name))

    def field(self, op, args):
        """Lower an object operation, yielding zero for an invalid object number."""
        name = op.name[2:]
        obj = args[0]
        valid = self.cmp("ne", obj, 0)
        if name == "insert":
            valid = self.binary("andi", valid, self.cmp("ne", args[1], 0))
        if name in ("attr", "setattr"):
            valid = self.binary("andi", valid, self.cmp("ult", args[1], 8 * self.flags))
        body = self.block()
        end = self.block(*op.types[1])
        end.args = list(zip(op.res, op.types[1], strict=True))
        self.branch(valid, body, end, otherwise=[self.num(0, t) for t in op.types[1]])
        self.enter(body)
        if name in LINKS:
            self.br(end, self.read(self.link(obj, name), self.width))
        elif name in ("attr", "setattr"):
            self.flag(op, obj, args[1], end)
        elif name in ("insert", "remove"):
            self.move(obj, args[1] if name == "insert" else None)
            self.br(end)
        elif name == "proplen":
            tag = self.read(self.add(obj, -1))
            size = self.short_size(tag)
            if not self.small:
                size = self.select(self.cmp("uge", tag, 128), self.long_size(tag), size)
            self.br(end, size)
        else:
            self.lookup(name, args, end)
        self.enter(end)

    def flag(self, op, obj, bit, end):
        """Test, set or clear one attribute bit of an object."""
        addr = self.add(self.entry(obj, 0), self.binary("shrui", bit, 3))
        mask = self.binary("shrui", self.num(128), self.binary("andi", bit, 7))
        byte = self.read(addr)
        if op.res:
            self.br(end, self.cmp("ne", self.binary("andi", byte, mask), 0))
            return
        if op.prop("has") == "true":
            new = self.binary("ori", byte, mask)
        else:
            new = self.binary("andi", byte, self.binary("xori", mask, 255))
        self.store(addr, new)
        self.br(end)

    def move(self, obj, dest):
        """Detach an object from its parent; given dest, make it dest's first child."""
        parent_at = self.link(obj, "parent")
        sibling_at = self.link(obj, "sibling")
        parent = self.read(parent_at, self.width)
        unlink, done = self.block(), self.block()
        self.branch(self.cmp("ne", parent, 0), unlink, done)
        self.enter(unlink)
        following = self.read(sibling_at, self.width)
        walk = self.block("i16", "i32")
        found, advance, clear = self.block(), self.block(), self.block()
        self.br(walk, self.link(parent, "child"), self.num(0, "i32"))
        slot, hops = self.enter(walk)
        current = self.read(slot, self.width)
        self.branch(self.cmp("eq", current, obj), found, advance)
        self.enter(advance)
        more = self.block()
        self.branch(self.cmp("eq", current, 0), clear, more)
        self.enter(more)
        self.guard(self.cmp("ult", hops, 65536))
        self.br(walk, self.link(current, "sibling"), self.add(hops, 1))
        self.enter(found)
        self.store(slot, following, self.width)
        self.br(clear)
        self.enter(clear)
        self.store(parent_at, self.num(0), self.width)
        self.store(sibling_at, self.num(0), self.width)
        self.br(done)
        self.enter(done)
        if dest is not None:
            head = self.link(dest, "child")
            self.store(sibling_at, self.read(head, self.width), self.width)
            self.store(parent_at, dest, self.width)
            self.store(head, obj, self.width)

    def long_size(self, byte):
        """Return the data size encoded in a second property size byte."""
        width = self.binary("andi", byte, 63)
        return self.select(self.cmp("eq", width, 0), self.num(64), width)

    def short_size(self, byte):
        """Return the data size encoded in a single property size byte."""
        return self.add(self.binary("shrui", byte, 5 if self.small else 6), 1)

    def record(self, addr):
        """Return the number, data address and data size of the property at addr."""
        tag = self.read(addr)
        number = self.binary("andi", tag, 31 if self.small else 63)
        data = self.add(addr, 1)
        small = self.short_size(tag)
        if self.small:
            return number, data, small
        long = self.block()
        ready = self.block("i16", "i16")
        self.branch(self.cmp("uge", tag, 128), long, ready, otherwise=[data, small])
        self.enter(long)
        self.br(ready, self.add(data, 1), self.long_size(self.read(data)))
        data, size = self.enter(ready)
        return number, data, size

    def lookup(self, name, args, end):
        """Walk an object's property list to the record for key and lower the access."""
        obj, key = args[:2]
        table = self.read(self.entry(obj, self.stride - 2), 2)
        skip = self.add(self.binary("muli", self.read(table), 2), 1)
        first = self.add(self.wide(table), self.wide(skip))
        limit = key
        if name == "propnext":
            limit = self.select(self.cmp("eq", key, 0), self.num(65535), key)
        walk = self.block("i32")
        match = self.block()
        self.br(walk, first)
        (offset,) = self.enter(walk)
        number, data, size = self.record(self.check(offset, 1))
        after = self.add(self.wide(data), self.wide(size))
        self.branch(self.cmp("ule", number, limit), match, walk, otherwise=[after])
        self.enter(match)
        same = self.cmp("eq", number, key)
        valid = self.binary("andi", same, self.cmp("ne", key, 0))
        if name == "propnext":
            next_field = self.block()
            self.branch(self.cmp("eq", key, 0), end, next_field, then=[number])
            self.enter(next_field)
            self.guard(same)
            self.br(end, self.record(self.check(after, 1))[0])
        elif name == "propaddr":
            self.br(end, self.select(valid, data, self.num(0)))
        else:
            self.value(name, args, valid, (data, size), end)

    def value(self, name, args, valid, found, end):
        """Read or write a located property value; an absent read yields its default."""
        data, size = found
        if name == "prop":
            present, missing = self.block(), self.block()
            self.branch(valid, present, missing)
            self.enter(missing)
            addr = self.add(
                self.binary("muli", self.wide(args[1]), 2), self.layout["objects"] - 2
            )
            self.br(end, self.read(addr, 2))
            self.enter(present)
        else:
            self.guard(valid)
        byte, word = self.block(), self.block()
        self.branch(self.cmp("eq", size, 1), byte, word)
        for width, block in enumerate((byte, word), 1):
            self.enter(block)
            if name == "setprop":
                self.store(data, args[2], width)
                self.br(end)
            else:
                self.br(end, self.read(data, width))
