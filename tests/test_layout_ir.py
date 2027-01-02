"""Check the physical IR against hand-assembled control flow and nested calls."""

import json
import sys

from deity_informant_ir import layout as ir

from deity_informant_zcode import layout_ir
from deity_informant_zcode.assembly import encode


def _image(code):
    image = bytearray(768)
    image[0] = 3
    image[4:16] = bytes.fromhex("0300 0300 0200 0040 0100 0200")
    image[512:516] = bytes.fromhex("00 07 0000")
    return bytes(image) + bytes.fromhex(code)


def test_branch(tmp_path, monkeypatch):
    """A conditional return branch splits blocks and keeps typed locations."""
    path = tmp_path / "branch.z3"
    image = _image("14 01 02 10 a0 10 c1 ba")
    path.write_bytes(image)
    output = tmp_path / "layout.json"
    monkeypatch.setattr(sys, "argv", ["layout_ir", str(path), str(output)])
    layout_ir.main()
    program = ir.decode(output.read_bytes())
    assert program.version == 3 and program.entry == 768
    assert program.data == (ir.Data(0, image[:768]),)
    first, last = program.functions[0].blocks
    add, check = first.ops
    assert add.kind == "add"
    assert add.output == ir.Location("global", 0, 8)
    assert check.inputs == (add.output,)
    assert check.branch == ir.Branch(True, None, 1, 8)
    assert check.successors == (last.address,)
    assert last.ops[0].kind == "quit"
    assert json.loads(program.attrs["abbreviations"]) is not None


def test_call():
    """A call resolves its callee, whose defaults and locals are recovered."""
    image = _image("e0 3f 0185 00 ba 00000000 01 abcd ab 01")
    program = layout_ir.convert(image)
    caller, callee = program.functions
    call, _ = caller.blocks[0].ops
    assert call.inputs == (ir.Location("const", 389, 16),)
    assert call.output == ir.Location("stack", 0, 8)
    assert call.callee == callee.address == 778
    assert callee.defaults == (0xABCD,)
    (ret,) = callee.blocks[0].ops
    assert ret.inputs == (ir.Location("local", 0, 8),)
    assert program.data == (ir.Data(0, image[:768]), ir.Data(774, bytes(4)))


def test_inline():
    """Inline text is decoded and kept inside the instruction's extent."""
    image = _image("b2 98e8 ba")
    program = layout_ir.convert(image)
    text, halt = program.functions[0].blocks[0].ops
    assert text.kind == "print_text" and text.text == "abc"
    assert text.attrs["phrases"] == ""
    assert text.pc + text.size == halt.pc
    assert program.data == (ir.Data(0, image[:768]),)


def test_obsolete_status():
    """The version 3 status opcode in a later story stays a legacy operation."""
    image = bytearray(_image("bc ba"))
    image[0] = 5
    op = layout_ir.convert(bytes(image)).functions[0].blocks[0].ops[0]
    assert op.kind == "legacy_status"
    assert encode(5, op) == bytes([188])
