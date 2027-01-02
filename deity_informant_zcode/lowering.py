"""Architecture lowering adapted from invisisolver, with all data operations in SSA."""

from llvm_irbridge import ir

from .builder import RAM
from .frame import Frame, VARIABLES
from .objects import FIELDS, Objects

PRINTS = "text line char num unicode address string object table form".split()
STOPS = "quit restart fault".split()
HOST = frozenset("line key random catch throw getvar setvar push pop".split())


class Lower(Objects):
    """Lower z dialect operations to standard MLIR and runtime calls."""

    def __init__(self, layout):
        super().__init__(layout)
        self.counted = set()

    def arithmetic(self, op, args):
        """Lower signed division, remainder and the two variable shifts."""
        a, b = args
        if op.name in ("z.div", "z.rem"):
            self.guard(self.cmp("ne", b, 0))
            signed = [self.op("arith.extsi", [v], ["i32"]) for v in args]
            name = "arith.divsi" if op.name == "z.div" else "arith.remsi"
            self.op(
                "arith.trunci",
                [self.op(name, signed, ["i32"])],
                ["i16"],
                results=op.res,
            )
            return
        distance = self.binary("subi", self.num(0), b)
        left = self.binary("shli", a, self.binary("andi", b, 15))
        zero = self.num(0)
        left = self.select(self.cmp("ult", b, 16), left, zero)
        if op.name == "z.ash":
            right = self.binary("shrsi", a, self.binary("minui", distance, 15))
        else:
            right = self.binary("shrui", a, self.binary("andi", distance, 15))
            right = self.select(self.cmp("ult", distance, 16), right, zero)
        self.op(
            "arith.select",
            [self.cmp("slt", b, 0), right, left],
            ["i16"],
            results=op.res,
        )

    def scan(self, op, args):
        """Lower a table scan to a loop yielding the matching address or zero."""
        needle, base, count, form = args
        end = self.block("i16")
        end.args = [(op.res[0], "i16")]
        loop = self.block("i16", "i16")
        test = self.block()
        stride = self.binary("andi", form, 127)
        wide = self.cmp("ne", self.binary("andi", form, 128), 0)
        self.br(loop, base, count)
        at, remaining = self.enter(loop)
        self.branch(self.cmp("eq", remaining, 0), end, test, then=[self.num(0)])
        self.enter(test)
        word, byte, compare = self.block(), self.block(), self.block("i16")
        self.branch(wide, word, byte)
        for width, block in enumerate((byte, word), 1):
            self.enter(block)
            self.br(compare, self.read(at, width))
        (value,) = self.enter(compare)
        self.branch(
            self.cmp("eq", value, needle),
            end,
            loop,
            [at],
            [self.add(at, stride), self.add(remaining, -1)],
        )
        self.enter(end)

    def copy(self, args):
        """Lower a table copy or zero fill to a byte loop."""
        src, dest, size = args
        neg = self.cmp("slt", size, 0)
        count = self.select(neg, self.binary("subi", self.num(0), size), size)
        overlap = self.cmp("ult", self.binary("subi", dest, src), count)
        backward = self.binary("andi", self.cmp("sgt", size, 0), overlap)
        clear = self.cmp("eq", dest, 0)
        base = self.select(clear, src, dest)
        loop, body, end = self.block("i16"), self.block(), self.block()
        read, store = self.block(), self.block("i16")
        self.br(loop, self.num(0))
        (i,) = self.enter(loop)
        self.branch(self.cmp("ult", i, count), body, end)
        self.enter(body)
        following = self.add(i, 1)
        offset = self.select(backward, self.binary("subi", count, following), i)
        self.branch(clear, store, read, then=[self.num(0)])
        self.enter(read)
        self.br(store, self.read(self.add(src, offset)))
        (byte,) = self.enter(store)
        self.store(self.add(base, offset), byte)
        self.br(loop, following)
        self.enter(end)

    def operation(self, op, frame):
        """Lower one operation into the current block."""
        self.site = op.where
        if op.name == "func.call" and op.prop("callee")[1:] in self.counted:
            given = (
                op.int_prop("z.given")
                if op.prop("z.given") is not None
                else len(op.args)
            )
            op.args.insert(0, self.num(given)[0])
            op.types[0].insert(0, "i16")
        if not op.name.startswith("z."):
            self.ops.append(op)
            return
        name = op.name[2:]
        args = list(zip(op.args, op.types[0], strict=True))
        if frame and (op.name in VARIABLES or name in ("push", "pop")):
            frame.lower(op, args)
        elif name in ("get", "set", "loadb", "loadw", "storeb", "storew"):
            self.transfer(op, args)
        elif name in FIELDS:
            self.field(op, args)
        elif name in ("lsh", "ash", "div", "rem"):
            self.arithmetic(op, args)
        elif name == "scan":
            self.scan(op, args)
        elif name == "copy":
            self.copy(args)
        elif name == "arguments":
            self.finish(op, ("%given", "i16"))
        else:
            self.runtime(op, name, args)

    def runtime(self, op, name, args):
        """Lower an operation to a call of its vm_ runtime function."""
        if name == "print":
            name = "print_" + PRINTS[op.int_prop("kind")]
            if op.prop("at") is not None:
                args.append(self.num(op.int_prop("at"), "i32"))
        elif name == "sys":
            name = f"sys_{op.prop('name')}_{len(args)}_{len(op.res)}"
        elif name == "dispatch":
            name += f"_{len(args)-1}"
        elif name == "stop":
            name = STOPS[op.int_prop("kind")]
        elif name == "jump":
            args.insert(0, self.num(op.int_prop("address"), "i32"))
        elif name not in HOST:
            raise ValueError(f"unsupported operation {op.name}")
        self.call("vm_" + name, args, op.types[1], op.res)
        if op.name in ("z.stop", "z.throw", "z.jump"):
            self.op("func.return", [self.num(0)], [])

    def convert(self, module, data, helpers):
        """Rewrite every function in module and return standard MLIR text."""
        module.props = module.attrs = ""
        funcs = module.regions[0][0].ops
        self.counted = {
            fn.prop("sym_name").strip('"')
            for fn in funcs
            if any(op.name == "z.arguments" for op in fn.walk())
        }
        for fn in funcs:
            frame = Frame.analyze(self, fn, data)
            blocks = fn.regions[0]
            if fn.prop("sym_name").strip('"') in self.counted:
                prefix = "i16, " if blocks[0].args else "i16"
                fn.props = fn.props.replace(
                    "function_type = (", "function_type = (" + prefix, 1
                )
                blocks[0].args.insert(0, ("%given", "i16"))
            self.blocks = []
            for i, b in enumerate(blocks):
                if frame:
                    frame.height = frame.heights[b.name]
                original = b.ops
                b.ops = []
                self.blocks.append(b)
                self.ops = b.ops
                if not i:
                    self.site = fn.where
                    self.op("memref.get_global", [], [RAM], "name = @ram", ["%ram"])
                for op in original:
                    self.operation(op, frame)
            if frame:
                blocks[0].ops[:0] = frame.allocations
            blocks[:] = self.blocks
        for op in module.walk():
            if op.attrs:
                op.props = op.props.removesuffix(op.attrs).removesuffix(", ")
                op.attrs = ""
        decls = [f"memref.global @ram : {RAM}"]
        for key, (ins, outs) in self.decls.items():
            decls.append(
                f"func.func private @{key}({', '.join(ins)}) -> ({', '.join(outs)})"
            )
        module.regions[0][0].ops[:0] = (
            ir.parse("module {\n" + "\n".join(decls) + "\n}").regions[0][0].ops
        )
        return (
            "module {\n"
            + "".join(ir.generic(fn) for fn in funcs)
            + "\n".join(helpers)
            + "\n}"
        )
