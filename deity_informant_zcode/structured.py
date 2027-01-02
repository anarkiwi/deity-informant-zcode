"""Lift promoted PCode to the architecture-independent DI word SSA format."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from llvm_irbridge import execute

from .lowering import PRINTS, STOPS
from .packing import routine_terms
from .provider import story_image
from .semantic import semantic_data

try:
    from deity_informant_ir import structured as di
except ImportError:
    di = None


def encode_graph(module, image, decoder):
    """Return the graph and its serialized form for export."""
    graph = convert(module, image, decoder=decoder)
    return graph, di.encode(graph)


_COMPARE = "eq ne slt sle sgt sge ult ule ugt uge".split()
_NAMES = {
    "arith." + name + "i": name for name in ("add", "sub", "mul", "and", "or", "xor")
}
_NAMES.update(
    {
        "arith.constant": "constant",
        "arith.select": "select",
        "func.call": "call",
        "func.return": "return",
        "cf.br": "jump",
        "cf.cond_br": "branch",
        "ub.poison": "poison",
        "z.get": "global_read",
        "z.set": "global_write",
        "z.getvar": "local_read",
        "z.setvar": "local_write",
        "z.dispatch": "indirect_call",
        "z.sys": "system",
        "z.stop": "halt",
        "z.loadb": "load_byte",
        "z.loadw": "load_word",
        "z.storeb": "store_byte",
        "z.storew": "store_word",
        "z.setattr": "set_attr",
        "z.prop": "property",
        "z.setprop": "set_property",
        "z.propaddr": "property_address",
        "z.proplen": "property_length",
        "z.propnext": "property_next",
        "z.lsh": "logical_shift",
        "z.ash": "arithmetic_shift",
        "z.throw": "halt",
        "z.jump": "halt",
    }
)
_NAMES.update(
    {
        "z." + name: name
        for name in (
            "print line key random div rem push pop arguments catch"
            " attr parent child sibling insert remove scan copy"
        ).split()
    }
)


def _strings(image, decoder):
    with TemporaryDirectory() as directory:
        path = Path(directory) / "story"
        path.write_bytes(image)
        info = json.loads(
            execute([str(decoder), "disasm", str(path), "--json"], "").stdout
        )
    if info["sha256"] != sha256(image).hexdigest():
        raise ValueError("text decoder story mismatch")
    return {
        ins["pc"] + 1: ins["text"]
        for fn in info["routines"]
        for ins in fn["code"]
        if ins["text"] is not None
    }


def _kind(op):
    if op.name == "arith.cmpi":
        return _COMPARE[op.int_prop("predicate")]
    if op.name not in _NAMES:
        raise ValueError(f"unsupported structured operation {op.name}")
    return _NAMES[op.name]


def _halt(op):
    if op.name == "z.jump":
        return {"kind": "jump", "address": op.int_prop("address")}
    return {"kind": "throw" if op.name == "z.throw" else STOPS[op.int_prop("kind")]}


def _attrs(op, kind, strings):
    if kind == "print":
        attrs = {"kind": PRINTS[op.int_prop("kind")]}
        if attrs["kind"] == "text":
            address = op.int_prop("at")
            if address not in strings:
                raise ValueError(f"missing decoded text at {address}")
            attrs.update(address=address, text=strings[address])
        return attrs
    if kind == "system":
        return {
            "name": op.prop("name"),
            "reads": "reads" in op.properties,
            "writes": "writes" in op.properties,
        }
    if kind == "halt":
        return _halt(op)
    if kind == "constant":
        return {"value": op.int_prop("value") & 65535}
    if kind == "call":
        given = (
            op.int_prop("z.given") if op.prop("z.given") is not None else len(op.args)
        )
        return {"callee": op.prop("callee").removeprefix("@"), "given": given}
    if kind in ("global_read", "global_write"):
        return {"index": op.int_prop("variable") - 16}
    if kind == "set_attr":
        return {"has": op.prop("has") == "true"}
    return {}


def _operation(op, strings):
    kind = _kind(op)
    attrs = _attrs(op, kind, strings)
    if op.types[1]:
        attrs["type"] = ",".join(op.types[1])
    edges = tuple(
        di.Edge(target, tuple(op.args[i] for i in positions))
        for target, positions, _ in op.edges()
    )
    args = op.args[: int(kind == "branch")] if edges else op.args
    pc = int(op.where.split(":")[1]) if op.where.startswith('"story":') else None
    return di.Op(kind, tuple(args), tuple(op.res), attrs, edges, pc)


def _function(fn, data, strings):
    if fn.name != "func.func" or not fn.regions[0]:
        raise ValueError("expected a function body")
    blocks = tuple(
        di.Block(
            block.name or "entry",
            tuple(x for x, _ in block.args),
            tuple(_operation(op, strings) for op in block.ops),
        )
        for block in fn.regions[0]
    )
    address = fn.int_prop("z.address") if fn.prop("z.address") is not None else None
    size = len(blocks[0].params)
    defaults = (0,) * size
    if address is not None and data[0] < 5:
        end = address + 1 + 2 * size
        if address < 0 or end > len(data):
            raise ValueError("truncated default arguments")
        defaults = tuple(
            int.from_bytes(data[i : i + 2], "big") for i in range(address + 1, end, 2)
        )
    return di.Function(fn.prop("sym_name"), blocks, defaults, address)


def convert(module, image=None, *, decoder="dezorkify"):
    """Capture an immutable graph before target-specific runtime or memory lowering."""
    if di is None:
        raise RuntimeError("DI word SSA requires deity-informant-zcode[structured]")
    story = story_image(module, image)
    data = story.data
    layout = story.layout
    version = data[0]
    packing, routine_offset = routine_terms(data)
    attrs = dict(
        layout,
        architecture="zcode",
        packing=packing,
        routine_offset=routine_offset,
        string_offset=(
            8 * int.from_bytes(data[42:44], "big") if version in (6, 7) else 0
        ),
    )
    if story.sha256:
        attrs["sha256"] = story.sha256
    start = layout["globals_base"]
    words = tuple(
        int.from_bytes(data[i : i + 2], "big")
        for i in range(start, min(start + 480, layout["limit"] - 1), 2)
    )
    strings = {}
    if any(op.name == "z.print" and op.prop("at") is not None for op in module.walk()):
        strings = _strings(image or data, decoder)
    functions = tuple(_function(fn, data, strings) for fn in module.regions[0][0].ops)
    if version == 3 and data[8:10] != b"\0\0":
        attrs["zcode_data"] = semantic_data(image or data, functions)
    entry = module.prop("z.entry")
    if not entry:
        raise ValueError("missing Z-code program entry")
    program = di.Program(
        entry.removeprefix("@"), functions, words, (di.Data(0, data),), attrs=attrs
    )
    di.validate(program)
    return program
