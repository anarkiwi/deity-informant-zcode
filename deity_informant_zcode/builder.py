"""Typed SSA and checked byte accesses. Adapted from invisisolver's DI exporter."""

from llvm_irbridge import ir

RAM = "memref<65536xi8>"


class Builder:
    def __init__(self, layout):
        self.layout = layout
        self.serial = 0
        self.decls = {}
        self.ops = []
        self.site = ""
        self.blocks = []

    def fresh(self):
        self.serial += 1
        return f"zc{self.serial}"

    def op(self, name, args, outputs, props="", results=None):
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
        return self.op("arith.constant", [], [typ], f"value = {value} : {typ}")

    def call(self, name, args, outputs, results=None):
        signature = ([t for _, t in args], outputs)
        if self.decls.setdefault(name, signature) != signature:
            raise ValueError(f"inconsistent declaration {name}")
        return self.op("func.call", args, outputs, "callee = @" + name, results)

    def binary(self, kind, x, y):
        if isinstance(y, int):
            y = self.num(y, x[1])
        return self.op("arith." + kind, [x, y], [x[1]])

    def add(self, x, y):
        return self.binary("addi", x, y)

    def cmp(self, pred, x, y):
        if isinstance(y, int):
            y = self.num(y, x[1])
        code = "eq ne slt sle sgt sge ult ule ugt uge".split().index(pred)
        return self.op("arith.cmpi", [x, y], ["i1"], f"predicate = {code} : i64")

    def select(self, cond, yes, no):
        return self.op("arith.select", [cond, yes, no], [yes[1]])

    def wide(self, x):
        return self.op("arith.extui", [x], ["i32"])

    def word(self, x):
        return self.op("arith.trunci", [x], ["i16"])

    def block(self, *types):
        return ir.Block(self.fresh(), [("%" + self.fresh(), t) for t in types])

    def enter(self, block):
        self.blocks.append(block)
        self.ops = block.ops
        return block.args

    def br(self, dest, *args):
        self.op("cf.br", args, [])
        self.ops[-1].succs = [dest.name]

    def branch(self, test, yes, no, then=(), otherwise=()):
        self.op(
            "cf.cond_br",
            [test, *then, *otherwise],
            [],
            f"operandSegmentSizes = array<i32: 1, {len(then)}, {len(otherwise)}>",
        )
        self.ops[-1].succs = [yes.name, no.name]

    def guard(self, test):
        good, bad = self.block(), self.block()
        self.branch(test, good, bad)
        self.enter(bad)
        self.call("vm_fault", [], [])
        self.op("func.return", [self.num(0)], [])
        self.enter(good)

    def check(self, addr, width, store=False):
        end = self.layout["dynamic_end" if store else "limit"] - width
        if end < 65535 or addr[1] == "i32":
            self.guard(self.cmp("ule", addr, end))
        return self.word(addr) if addr[1] == "i32" else addr

    def byte(self, addr, value=None):
        index = self.op("arith.index_castui", [addr], ["index"])
        args = [("%ram", RAM), index]
        if value is not None:
            return self.op("memref.store", [value, *args], [])
        return self.op("memref.load", args, ["i8"])

    def read(self, addr, width=1):
        at = self.check(addr, width)
        first = self.op("arith.extui", [self.byte(at)], ["i16"])
        if width == 1:
            return first
        second = self.op("arith.extui", [self.byte(self.add(at, 1))], ["i16"])
        return self.binary("ori", self.binary("shli", first, 8), second)

    def store(self, addr, value, width=1):
        at = self.check(addr, width, True)
        if width == 2:
            hi = self.binary("shrui", value, 8)
            self.byte(at, self.op("arith.trunci", [hi], ["i8"]))
            at = self.add(at, 1)
        self.byte(at, self.op("arith.trunci", [value], ["i8"]))

    def finish(self, op, value):
        if op.res:
            self.op("arith.ori", [value, value], op.types[1], results=op.res)

    def transfer(self, op, args):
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
