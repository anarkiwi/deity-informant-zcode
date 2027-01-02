"""Recover typed physical locations and basic blocks before SSA promotion."""

import argparse
from importlib import import_module
import json
from pathlib import Path

from tqdm import tqdm

from deity_informant_ir import layout as ir
from deity_informant_ir.structured import Data
from .literal import choices
from ._recovery import callbacks, recover, remaining

KINDS = {
    "je": "eq",
    "jl": "slt",
    "jg": "sgt",
    "jz": "zero",
    "dec_chk": "decrement_lt",
    "inc_chk": "increment_gt",
    "jin": "has_parent",
    "test": "has_bits",
    "test_attr": "has_attribute",
    "set_attr": "set_attribute",
    "clear_attr": "clear_attribute",
    "store": "write_variable",
    "load": "read_variable",
    "insert_obj": "insert",
    "remove_obj": "remove",
    "loadw": "load_word",
    "loadb": "load_byte",
    "storew": "store_word",
    "storeb": "store_byte",
    "get_prop": "property",
    "get_prop_addr": "property_address",
    "get_next_prop": "property_next",
    "get_prop_len": "property_length",
    "put_prop": "set_property",
    "mod": "rem",
    "get_sibling": "sibling",
    "get_child": "child",
    "get_parent": "parent",
    "inc": "increment",
    "dec": "decrement",
    "print_addr": "print_address",
    "print_obj": "print_object",
    "print_paddr": "print_packed",
    "print_num": "print_number",
    "print_char": "print_character",
    "print": "print_text",
    "ret": "return",
    "rtrue": "return_true",
    "rfalse": "return_false",
    "print_ret": "print_line_return_true",
    "ret_popped": "return_pop",
    "new_line": "newline",
    "sread": "read_line",
    "aread": "read_line",
    "read_char": "read_key",
    "log_shift": "logical_shift",
    "art_shift": "arithmetic_shift",
    "check_arg_count": "argument_given",
    "get_wind_prop": "window_property",
    "put_wind_prop": "set_window_property",
    "call": "call",
    "call_vs": "call",
    "call_vs2": "call",
    "call_vn": "call",
    "call_vn2": "call",
    "call_1n": "call",
    "call_2n": "call",
    "call_1s": "call",
    "call_2s": "call",
}


def _variable(value):
    if not value:
        return ir.Location("stack", 0, 8)
    if value < 16:
        return ir.Location("local", value - 1, 8)
    return ir.Location("global", value - 16, 8)


def _operand(item):
    if "variable" in item:
        return _variable(item["variable"])
    if "large" in item:
        return ir.Location("const", item["large"], 16)
    return ir.Location("const", item["small"], 8)


def _form(first, name):
    if first == 190:
        return "extended", 3
    if first < 128:
        return "two", 1
    if first < 176:
        return "one", 1
    if first < 192:
        return "zero", 1
    if first < 224:
        return "variable_two", 2
    if name in ("call_vs2", "call_vn2"):
        return "wide", 3
    return "variable", 2


def _alphabet(image):
    start = int.from_bytes(image[52:54], "big") if image[0] >= 5 else 0
    return image[start : start + 78] if start else b""


def _op(ins, image):
    pc = ins["pc"]
    size = ins["next"] - pc
    name = ins["op"]
    if name == "nop" and image[pc] == 0xBC and image[0] > 3:
        name = "legacy_status"
    form, head = _form(image[pc], name)
    inputs = tuple(map(_operand, ins["operands"]))
    output = None if ins["store"] is None else _variable(ins["store"])
    branch = ins["branch"]
    if branch:
        width = (
            size
            - head
            - sum(arg.width // 8 for arg in inputs)
            - int(output is not None)
        )
        if width not in (1, 2):
            raise ValueError(f"inconsistent branch at {pc}")
        to = branch["to"]
        result = {"rtrue": 1, "rfalse": 0}.get(to)
        branch = ir.Branch(
            branch["when"], to if result is None else None, result, width * 8
        )
    return ir.Op(
        pc,
        size,
        KINDS.get(name, name),
        inputs,
        output,
        branch,
        ins["text"],
        ins["call"],
        tuple(ins["successors"]),
        (
            {
                "form": form,
                "phrases": choices(image[pc + 1 : pc + size], _alphabet(image)),
            }
            if name in ("print", "print_ret")
            else {"form": form}
        ),
    )


def _blocks(fn, image):
    leaders = {fn["entry"]}
    for ins in fn["code"]:
        if ins["branch"] or ins["op"] == "jump":
            leaders.update(ins["successors"])
    ops = []
    for ins in fn["code"]:
        if ops and (
            ins["pc"] in leaders
            or ops[-1].successors != (ins["pc"],)
            or ops[-1].pc + ops[-1].size != ins["pc"]
        ):
            yield ir.Block(ops[0].pc, tuple(ops))
            ops = []
        ops.append(_op(ins, image))
    if ops:
        yield ir.Block(ops[0].pc, tuple(ops))


def _regions(functions, image, issues):
    code = []
    for fn in functions:
        if fn.address is not None:
            code.append((fn.address, fn.entry))
        for block in fn.blocks:
            code.extend((op.pc, op.pc + op.size) for op in block.ops)
    end = 0
    for at, stop in sorted(code):
        if at < end:
            issues.append(ir.Issue("overlap", at, min(stop, end) - at))
        if at > end:
            yield Data(end, image[end:at])
        end = max(end, stop)
    if end < len(image):
        yield Data(end, image[end:])


def _issues(listing, audit, data):
    starts = [d.address for d in data]
    for item in audit["unexplained"]:
        for at, length in remaining(item, data, starts):
            yield ir.Issue("unexplained", at, length, json.dumps(item, sort_keys=True))
    for item in listing["unresolved"]:
        yield ir.Issue("indirect", item["pc"], 0, KINDS.get(item["op"], item["op"]))
    for item in listing["errors"]:
        yield ir.Issue("decode", item["pc"], 0, item["error"])
    for key in ("conflicts", "stranded_routines", "stranded_texts"):
        for item in audit[key]:
            yield ir.Issue(
                key, item["address"], item["length"], json.dumps(item, sort_keys=True)
            )


def convert(image):
    """Lift the independent disassembly and partition all story bytes."""
    story = import_module("dezorkify").Program(image, compiled=False)
    listing = story.disasm()
    audit = story.audit()
    info = story.info()
    issues = recover(story, image, audit, listing, info)
    callbacks(story, image, listing, info)
    functions = tuple(
        ir.Function(
            fn["address"],
            fn["entry"],
            tuple(fn["locals"]),
            fn["basis"],
            tuple(_blocks(fn, image)),
        )
        for fn in listing["routines"]
    )
    data = tuple(_regions(functions, image, issues))
    issues.extend(_issues(listing, audit, data))
    attrs = {
        "architecture": "zcode",
        "sha256": story.sha256,
        "abbreviations": json.dumps(info["abbreviations"]),
    }
    program = ir.Program(
        story.version,
        listing["initial_pc"],
        len(image),
        functions,
        data,
        tuple(issues),
        attrs,
    )
    ir.validate(program)
    return program


def export(path, output):
    """Write the encoded layout of the story at path and return a summary row."""
    program = convert(path.read_bytes())
    wire = ir.encode(program)
    with output.open("xb") as stream:
        stream.write(wire)
    return {
        "story": path.name,
        "status": "ok",
        "version": program.version,
        "sha256": program.attrs["sha256"],
        "routines": len(program.functions),
        "bytes": len(wire),
        "issues": len(program.issues),
        "overlap": sum(i.kind == "overlap" for i in program.issues),
        "unexplained": sum(i.length for i in program.issues if i.kind == "unexplained"),
    }


def main():
    """Export the physical layout of one story file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with tqdm(total=1, unit="story", desc=args.source.name) as progress:
        row = export(args.source, args.output)
        progress.set_postfix(routines=row["routines"], issues=row["issues"])
        progress.update()


if __name__ == "__main__":
    main()
