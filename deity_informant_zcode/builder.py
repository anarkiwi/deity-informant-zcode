"""Typed SSA and checked byte accesses. Adapted from invisisolver's DI exporter."""

from llvm_irbridge import ir

RAM = "memref<65536xi8>"


class Builder:
    """Append typed MLIR operations to the current block of a function."""

    def __init__(self, layout):
        self.layout = layout
        self.serial = 0
        self.decls = {}
        self.ops = []
        self.site = ""
        self.blocks = []

    def fresh(self):
        """Return an unused value or block name."""
        self.serial += 1
        return f"zc{self.serial}"

    def op(self, name, args, outputs, props="", results=None):
        """Append an operation and return its first result as a (name, type) pair."""
        if results is None:
            results = ["%" + self.fresh() for _ in outputs]
        self.ops.append(
            ir.Op(
                name,
                results,
                [x for x, _ in args],
                props,
                [],
                types=([t for _, t in args], outputs),
                where=self.site,
            )
        )
        if results:
            return results[0], outputs[0]
        return None

    def num(self, value, typ="i16"):
        """Return a constant of the given integer type."""
        return self.op("arith.constant", [], [typ], f"value = {value} : {typ}")

    def call(self, name, args, outputs, results=None):
        """Call a runtime function, declaring it with a consistent signature."""
        signature = ([t for _, t in args], outputs)
        if self.decls.setdefault(name, signature) != signature:
            raise ValueError(f"inconsistent declaration {name}")
        return self.op("func.call", args, outputs, "callee = @" + name, results)

    def binary(self, kind, x, y):
        """Apply an arith binary operation; an int y becomes a constant."""
        if isinstance(y, int):
            y = self.num(y, x[1])
        return self.op("arith." + kind, [x, y], [x[1]])

    def add(self, x, y):
        """Return the wrapping sum of x and y."""
        return self.binary("addi", x, y)

    def cmp(self, pred, x, y):
        """Return the i1 comparison of x and y under the named predicate."""
        if isinstance(y, int):
            y = self.num(y, x[1])
        code = "eq ne slt sle sgt sge ult ule ugt uge".split().index(pred)
        return self.op("arith.cmpi", [x, y], ["i1"], f"predicate = {code} : i64")

    def select(self, cond, yes, no):
        """Return yes when cond holds, otherwise no."""
        return self.op("arith.select", [cond, yes, no], [yes[1]])

    def wide(self, x):
        """Zero-extend a value to i32."""
        return self.op("arith.extui", [x], ["i32"])

    def word(self, x):
        """Truncate a value to i16."""
        return self.op("arith.trunci", [x], ["i16"])

    def block(self, *types):
        """Return a new block with one fresh argument per type."""
        return ir.Block(self.fresh(), [("%" + self.fresh(), t) for t in types])

    def enter(self, block):
        """Make block the insertion point and return its arguments."""
        self.blocks.append(block)
        self.ops = block.ops
        return block.args

    def br(self, dest, *args):
        """Branch unconditionally to dest, passing args."""
        self.op("cf.br", args, [])
        self.ops[-1].succs = [dest.name]

    def branch(self, test, yes, no, then=(), otherwise=()):
        """Branch to yes or no on test, passing each side its own arguments."""
        self.op(
            "cf.cond_br",
            [test, *then, *otherwise],
            [],
            f"operandSegmentSizes = array<i32: 1, {len(then)}, {len(otherwise)}>",
        )
        self.ops[-1].succs = [yes.name, no.name]

    def guard(self, test):
        """Fault and return unless test holds; continue in the passing block."""
        good, bad = self.block(), self.block()
        self.branch(test, good, bad)
        self.enter(bad)
        self.call("vm_fault", [], [])
        self.op("func.return", [self.num(0)], [])
        self.enter(good)

    def check(self, addr, width, store=False):
        """Guard width bytes at addr against the memory limit; return an i16 address."""
        end = self.layout["dynamic_end" if store else "limit"] - width
        if end < 65535 or addr[1] == "i32":
            self.guard(self.cmp("ule", addr, end))
        return self.word(addr) if addr[1] == "i32" else addr

    def _byte(self, addr, value=None):
        """Load the byte at addr, or store value there when given."""
        index = self.op("arith.index_castui", [addr], ["index"])
        args = [("%ram", RAM), index]
        if value is not None:
            return self.op("memref.store", [value, *args], [])
        return self.op("memref.load", args, ["i8"])

    def read(self, addr, width=1):
        """Return the bounds-checked byte or big-endian word at addr as i16."""
        at = self.check(addr, width)
        first = self.op("arith.extui", [self._byte(at)], ["i16"])
        if width == 1:
            return first
        second = self.op("arith.extui", [self._byte(self.add(at, 1))], ["i16"])
        return self.binary("ori", self.binary("shli", first, 8), second)

    def store(self, addr, value, width=1):
        """Write the low byte or big-endian word of value at a bounds-checked addr."""
        at = self.check(addr, width, True)
        if width == 2:
            hi = self.binary("shrui", value, 8)
            self._byte(at, self.op("arith.trunci", [hi], ["i8"]))
            at = self.add(at, 1)
        self._byte(at, self.op("arith.trunci", [value], ["i8"]))

    def finish(self, op, value):
        """Bind value to the result name of the operation being replaced."""
        if op.res:
            self.op("arith.ori", [value, value], op.types[1], results=op.res)

    def transfer(self, op, args):
        """Lower a global variable or table load or store to checked RAM accesses."""
        if op.name in ("z.get", "z.set"):
            offset = self.layout["globals_base"] + 2 * (op.int_prop("variable") - 16)
            at = self.num(offset, "i32")
            width = 2
        else:
            base, index = args[-2:]
            width = 1 if op.name.endswith("b") else 2
            at = self.add(base, index if width == 1 else self.add(index, index))
        if op.res:
            self.finish(op, self.read(at, width))
        else:
            self.store(at, args[0], width)
