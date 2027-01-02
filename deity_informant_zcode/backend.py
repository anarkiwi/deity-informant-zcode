"""Verified recovery independent of the C presentation layer."""

from dataclasses import dataclass
from pathlib import Path

from deity_informant_emitc import Options, emit
from llvm_irbridge import MLIR, PRINT, execute, ir

from .dispatch import specialize
from .lowering import Lower
from .provider import story_image


@dataclass(frozen=True)
class Program:
    """Recovered standard MLIR text and the metadata describing its functions."""

    mlir: str
    metadata: dict


def decode(path, decoder="dezorkify"):
    """Return the decoder's p-code MLIR text for the story at path."""
    return execute([str(decoder), "pcode", str(Path(path).resolve())], "").stdout


def promote(tools, pcode):
    """Parse p-code into a module with stack slots promoted to SSA values."""
    return tools.read(pcode, MLIR.module(MLIR.function("mem2reg")))


def recover(tools, module, image=None):
    """Consume a promoted module. Retain the source layout separately from SSA."""
    story = story_image(module, image)
    lower = Lower(story.layout)
    functions = {}
    for fn in module.regions[0][0].ops:
        if fn.name != "func.func" or not fn.regions or not fn.regions[0]:
            raise ValueError("expected a p-code function definition")
        functions[fn.prop("sym_name")] = {
            "address": fn.int_prop("z.address") if fn.prop("z.address") else None,
            "basis": fn.prop("z.basis"),
            "undefined_slots": [op.where for op in fn.walk() if op.name == "ub.poison"],
        }
    if not functions:
        raise ValueError("empty p-code")
    metadata = {
        "layout": story.layout,
        "entry": module.prop("z.entry"),
        "sha256": story.sha256,
        "functions": functions,
    }
    helpers, extern = specialize(module, story, metadata)
    for arity in sorted(extern):
        lower.decls[f"vm_dispatch_{arity}"] = (["i16"] * (arity + 1), ["i16"])
    standard = lower.convert(module, story.data, helpers)
    folded = MLIR.module(
        MLIR.function("mem2reg"),
        "canonicalize",
        "cse",
        MLIR.function("int-range-optimizations"),
        "canonicalize",
        "cse",
    ).run(tools, standard, args=PRINT)
    metadata.update(
        counted=sorted(lower.counted),
        runtime=sorted(lower.decls),
        poison=folded.stdout.count('"ub.poison"'),
    )
    return Program(folded.stdout, metadata)


def _presentation(tools, text):
    """Legalize only the C view for the integer subset accepted by EmitC."""
    module = ir.parse(text)
    declarations = {}
    support = []
    for op in module.walk():
        if op.name == "ub.poison":
            (ty,) = op.types[1]
            if ty not in ("i1", "i8", "i16", "i32", "index"):
                raise ValueError(f"unhandled poison type {ty}")
            symbol = "vm_poison_" + ty
            declarations[symbol] = f"func.func private @{symbol}() -> {ty}"
        elif op.name in ("arith.divsi", "arith.remsi"):
            if op.types[1] != ["i32"]:
                raise ValueError("expected widened division")
            symbol = "signed_" + op.name[6:]
            if symbol not in declarations:
                operator = "/" if op.name == "arith.divsi" else "%"
                support.append(f"""uint32_t {symbol}(uint32_t x, uint32_t y) {{
    int64_t a = (int64_t)(x ^ 0x80000000u) - 2147483648LL;
    int64_t b = (int64_t)(y ^ 0x80000000u) - 2147483648LL;
    return (uint32_t)(a {operator} b);
}}""")
                declarations[symbol] = f"func.func private @{symbol}(i32,i32) -> i32"
        else:
            continue
        op.name = "func.call"
        op.props = "callee = @" + symbol
        op.attrs = ""
    if declarations:
        decls = "\n".join(declarations.values())
        module.regions[0][0].ops[:0] = (
            ir.parse("module {\n" + decls + "\n}").regions[0][0].ops
        )
        text = MLIR.module("cse").run(tools, ir.generic(module), args=PRINT).stdout
    return text, support


def _deep(source):
    """EmitC indents four spaces per block. C11 5.2.4.1 guarantees 127 nested blocks."""
    return "\n" + "    " * 128 in source


def render(tools, program):
    """Return C source for a program and a map from C lines to source locations."""
    text, helpers = _presentation(tools, program.mlir)
    result = emit(text, options=Options(imported_data=True, preserve_loads=True))
    if not result.diagnostics and _deep(result.source):
        del result
        result = emit(
            text,
            options=Options(imported_data=True, preserve_loads=True, structured=False),
        )
    if result.diagnostics:
        raise ValueError(result.diagnostics)
    header = "\n".join(["#include <stdint.h>", "uint8_t ram[65536];", *helpers, ""])
    offset = header.count("\n")
    return header + result.source, {
        i + offset: locs for i, locs in result.source_map.items()
    }
