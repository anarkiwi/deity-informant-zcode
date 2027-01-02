"""Promote explicit evaluation stacks and indirectly addressed routine frames."""

from collections import deque

SLOT = "memref<i16>"
VARIABLES = {"z.getvar", "z.setvar"}


def depths(blocks):
    """Solve exact entry heights. A conflicting edge invalidates the whole frame."""
    index = {block.name: block for block in blocks}
    pending = deque([blocks[0]])
    heights = {blocks[0].name: 0}
    while pending:
        block = pending.popleft()
        height = heights[block.name]
        for op in block.ops:
            height += (op.name == "z.push") - (op.name == "z.pop")
            if height < 0:
                return None
        for dest in block.ops[-1].succs:
            if dest not in heights:
                heights[dest] = height
                pending.append(index[dest])
            elif heights[dest] != height:
                return None
    return heights if len(heights) == len(blocks) else None


class Frame:
    """Routine locals and evaluation stack held in per-slot allocations."""

    def __init__(self, builder, heights, count, fn):
        self.constants = {
            op.res[0]: op.int_prop("value") & 255
            for op in fn.walk()
            if op.name == "arith.constant" and op.types[1] == ["i16"]
        }
        self.builder = builder
        self.heights = heights
        self.count = count
        self.height = 0
        self.slots = {}
        self.allocations = []

    @classmethod
    def analyze(cls, builder, fn, data):
        """Return a frame for fn when its stack heights and local count are provable."""
        if fn.prop("z.explicit") not in ("depth", "name"):
            return None
        count = 0
        if any(op.name in VARIABLES for op in fn.walk()):
            if fn.prop("z.explicit") != "name" or fn.prop("z.address") is None:
                return None
            address = fn.int_prop("z.address")
            if not 0 <= address < len(data) or data[address] > 15:
                return None
            count = data[address]
        heights = depths(fn.regions[0])
        return cls(builder, heights, count, fn) if heights else None

    def slot(self, index, value=None):
        """Load the indexed slot, or store value into it when given."""
        b = self.builder
        if index not in self.slots:
            self.slots[index] = b.op(
                "memref.alloca", [], [SLOT], "operandSegmentSizes = array<i32: 0, 0>"
            )
            self.allocations.append(b.ops.pop())
        ref = self.slots[index]
        if value is None:
            return b.op("memref.load", [ref], ["i16"])
        b.op("memref.store", [value, ref], [])
        return None

    def lower(self, op, args):
        """Lower a push, pop or variable access to slot loads and stores."""
        b = self.builder
        if op.name == "z.push":
            self.height += 1
            self.slot(-self.height, args[0])
        elif op.name == "z.pop":
            b.finish(op, self.slot(-self.height))
            self.height -= 1
        else:
            number = self.constants.get(op.args[0])
            if number is not None and (
                1 <= number <= self.count or (number == 0 and self.height)
            ):
                index = number or -self.height
                if op.res:
                    b.finish(op, self.slot(index))
                else:
                    self.slot(index, args[1])
            else:
                self.variable(op, args)

    def variable(self, op, args):
        """Lower a variable access whose number is only known at run time."""
        b = self.builder
        number = b.binary("andi", args[0], 255)
        local, shared = b.block(), b.block()
        join = b.block(*op.types[1])
        b.branch(b.cmp("ult", number, 16), local, shared)
        b.enter(shared)
        offset = b.binary("shli", b.binary("subi", number, 16), 1)
        at = b.add(b.wide(offset), b.layout["globals_base"])
        if op.res:
            b.br(join, b.read(at, 2))
        else:
            b.store(at, args[1], 2)
            b.br(join)
        b.enter(local)
        first = 0 if self.height else 1
        valid = b.cmp("ule", number, self.count)
        if first:
            valid = b.binary("andi", valid, b.cmp("ne", number, 0))
        b.guard(valid)
        result = b.num(0)
        for n in range(first, self.count + 1):
            index = n or -self.height
            hit = b.cmp("eq", number, n)
            old = self.slot(index)
            if op.res:
                result = b.select(hit, old, result)
            else:
                self.slot(index, b.select(hit, args[1], old))
        b.br(join, *([result] if op.res else []))
        values = b.enter(join)
        if op.res:
            b.finish(op, values[0])
