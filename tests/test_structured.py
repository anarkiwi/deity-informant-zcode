"""Standalone DI word SSA export, validated without the ZIL backend."""

from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

from deity_informant_ir import structured as di
from llvm_irbridge import ir, Toolchain
import pytest

from deity_informant_zcode import cli, structured, survey

_BODY = """
func.func @main() -> i16 {
  %n = arith.constant -2 : i16 loc("story":75:1)
  %i = "z.get"() <{variable=16:i16}> : () -> i16
  %r = func.call @f(%n) {z.given=0:i32} : (i16) -> i16
  %ok = arith.cmpi slt, %r, %i : i16
  cf.cond_br %ok, ^yes(%i,%r:i16,i16), ^no(%n:i16)
^yes(%a:i16,%b:i16):
  "z.setattr"(%a,%b) <{has=true}> : (i16,i16) -> ()
  "z.storew"(%a,%b,%n) : (i16,i16,i16) -> ()
  "z.set"(%a) <{variable=16:i16}> : (i16) -> ()
  cf.br ^no(%b:i16)
^no(%value:i16):
  return %value : i16
}
func.func @f(%p:i16) -> i16 attributes {z.address=64:i32} {
  %x="z.sys"() <{name="save",reads,writes}> : () -> i16
  %y=arith.subi %p,%x : i16
  return %y : i16
}
"""


def _source(body=_BODY, version=3):
    image = bytearray(1024)
    image[0] = version
    image[6:16] = bytes.fromhex("004b 0000 0080 0100 0300")
    image[40:44] = bytes.fromhex("0002 0003")
    image[64:67] = bytes.fromhex("01 abcd")
    image[256:258] = bytes.fromhex("fedc")
    source = f"""module attributes {{
      z.entry=@main, z.sha256="{sha256(image).hexdigest()}", z.version={version}:i32,
      z.dynamic_end=768:i32, z.static_end=1024:i32,
      z.bytes=dense<"0x{image.hex()}"> : tensor<1024xi8>
    }} {{ {body} }}"""
    return source, bytes(image)


@pytest.mark.parametrize(
    "version,factor,offsets", [(3, 2, (0, 0)), (6, 4, (16, 24)), (8, 8, (0, 0))]
)
def test_graph(version, factor, offsets):
    """The structured graph carries packing terms, defaults, operations and edges."""
    source, image = _source(version=version)
    program = di.decode(di.encode(structured.convert(ir.parse(source), image)))
    assert program.entry == "main"
    assert program.attrs["packing"] == factor
    assert (program.attrs["routine_offset"], program.attrs["string_offset"]) == offsets
    assert program.attrs["sha256"] == sha256(image).hexdigest()
    assert program.data == (di.Data(0, image),)
    assert program.globals[0] == 0xFEDC
    main, fn = program.functions
    assert fn.address == 64 and fn.defaults == ((0xABCD,) if version == 3 else (0,))
    assert fn.blocks[0].ops[0].attrs == {
        "name": "save",
        "reads": True,
        "writes": True,
        "type": "i16",
    }
    first, yes, no = main.blocks
    const, load, call, compare, branch = first.ops
    assert const.pc == 75 and const.attrs["value"] == 65534
    assert load.attrs["index"] == 0 and yes.ops[2].attrs["index"] == 0
    assert call.attrs["callee"] == "f" and call.attrs["given"] == 0
    assert compare.kind == "slt" and branch.inputs == compare.outputs
    assert branch.edges == (
        di.Edge(yes.name, load.outputs + call.outputs),
        di.Edge(no.name, const.outputs),
    )
    assert yes.ops[0].attrs["has"] is True
    assert (
        yes.ops[1].kind == "store_word"
        and yes.ops[1].inputs == yes.params + const.outputs
    )
    assert yes.ops[-1].edges == (di.Edge(no.name, yes.params[1:]),)


def test_print(monkeypatch):
    """Print operations carry decoded text and a missing string is rejected."""
    body = """func.func @main() -> i16 {
    "z.print"() <{kind=0:i32,at=76:i32}> : () -> ()
    "z.print"() <{kind=1:i32}> : () -> ()
    "z.stop"() <{kind=0:i32}> : () -> ()
    }"""
    source, image = _source(body)
    records = [{"pc": 75, "text": 'A "message"'}, {"pc": 81, "text": None}]

    def disasm(args, stdin):
        assert args[1] == "disasm" and args[-1] == "--json" and not stdin
        assert Path(args[2]).read_bytes() == image
        return SimpleNamespace(
            stdout=json.dumps(
                {"sha256": sha256(image).hexdigest(), "routines": [{"code": records}]}
            )
        )

    monkeypatch.setattr(structured, "execute", disasm)
    module = ir.parse(source)
    txt, line, halt = structured.convert(module).functions[0].blocks[0].ops
    assert txt.attrs == {"kind": "text", "text": 'A "message"', "address": 76}
    assert line.attrs == {"kind": "line"}
    assert halt.kind == "halt" and halt.attrs == {"kind": "quit"}
    records.clear()
    with pytest.raises(ValueError, match="decoded text"):
        structured.convert(module)


@pytest.mark.parametrize(
    "old,new,error",
    [
        ("z.setattr", "z.other", "unsupported structured"),
        ("z.entry=@main,", "", "missing Z-code"),
        ("z.address=64", "z.address=1023", "truncated default"),
    ],
)
def test_reject(old, new, error):
    """Unsupported operations, a missing entry and truncated defaults are rejected."""
    source, _ = _source()
    with pytest.raises(ValueError, match=error):
        structured.convert(ir.parse(source.replace(old, new)))


def test_standalone(tmp_path):
    """Structured-only export writes just the graph and refuses C output."""
    source = tmp_path / "source.mlir"
    source.write_text(
        _source("func.func @main() -> i16 { %x=arith.constant 1:i16 return %x:i16 }")[
            0
        ],
        encoding="utf8",
    )
    output = tmp_path / "out"
    tools = Toolchain.resolve(["mlir-opt"], major=22)
    cli.export(tools, source, output, pcode=True, structured_only=True)
    assert {file.name for file in output.iterdir()} == {"structured.json"}
    assert di.decode((output / "structured.json").read_bytes()).entry == "main"
    with pytest.raises(ValueError, match="structured-only"):
        cli.export(tools, source, output, pcode=True, structured_only=True, c=True)


def test_survey(tmp_path):
    """Check the standalone survey does not require Clang or runtime lowering."""
    tools = Toolchain.resolve(["mlir-opt"], major=22)
    source, image = _source(
        "func.func @main() -> i16 { %x=arith.constant 7:i16 return %x:i16 }"
    )
    path = tmp_path / "sample.z3"
    path.write_bytes(image)
    decoder = tmp_path / "decoder"
    decoder.write_text("#!/bin/sh\ncat <<'END'\n" + source + "\nEND\n", encoding="utf8")
    decoder.chmod(0o700)
    row = survey.inspect(path, tools, None, decoder, tmp_path)
    assert row["status"] == "ok"
    result = di.decode((tmp_path / "sample.z3.json").read_bytes())
    assert result.functions[0].blocks[0].ops[0].attrs["value"] == 7
    assert row["sha256"] == sha256(image).hexdigest()
    assert row["routines"] == 1


def test_structured_requires_extra(monkeypatch):
    """Conversion without the structured extra raises a clear error."""
    monkeypatch.setattr(structured, "di", None)
    with pytest.raises(RuntimeError, match=r"deity-informant-zcode\[structured\]"):
        structured.convert(None)
