"""Independent fixed encodings for Z-machine instruction layouts."""

import pytest
from deity_informant_ir.layout import Branch, Location, Op
from deity_informant_zcode.assembly import assemble, encode

_SMALL = {"small": 2}
_VAR = {"variable": 10}
_LARGE = {"large": 256}
_TRUE = {"when": True, "to": "rtrue"}
_STACK = Location("stack", 0, 8)
_LOCAL = Location("local", 14, 8)
_GLOBAL = Location("global", 239, 8)
_CONST = Location("const", 1, 16)


@pytest.mark.parametrize(
    "version,case,expected",
    [
        (3, ("save", [], None, _TRUE), "b5 c1"),
        (4, ("save", [], 0, None), "b5 00"),
        (5, ("save", [], 16, None), "be 00 ff 10"),
        (4, ("pop", [], None, None), "b9"),
        (4, ("pop", [], None, None), "be 15 ff"),
        (6, ("pull", [], 1, None), "e9 ff 01"),
        (7, ("pull", [_VAR], None, None), "e9 bf 0a"),
        (8, ("not", [_LARGE], 1, None), "f8 3f 01 00 01"),
        (3, ("not", [_VAR], 0, None), "af 0a 00"),
        (5, ("add", [_VAR, _SMALL], 16, None), "54 0a 02 10"),
        (5, ("add", [_SMALL, _VAR], 16, None), "34 02 0a 10"),
        (
            5,
            ("je", [_LARGE, _VAR, _SMALL, _SMALL], None, _TRUE),
            "c1 25 01 00 0a 02 02 c1",
        ),
        (
            5,
            ("call_vs2", [_LARGE, _SMALL, _VAR, _SMALL, _VAR], 0, None),
            "ec 19 bf 01 00 02 0a 02 0a 00",
        ),
        (5, ("get_child", [_VAR], 0, {"when": False, "to": 100}), "a2 0a 00 3f fd"),
        (5, ("jz", [_SMALL], None, {"when": False, "to": 164}), "90 02 7f"),
        (5, ("jz", [_SMALL], None, {"when": True, "to": 166}), "90 02 80 40"),
    ],
)
def test_forms(version, case, expected):
    """Version, count and operand widths determine the opcode form."""
    name, args, store, branch = case
    raw = bytes.fromhex(expected)
    instruction = {
        "pc": 100,
        "next": 100 + len(raw),
        "op": name,
        "operands": args,
        "store": store,
        "branch": branch,
    }
    assert assemble(version, instruction) == raw


def test_width():
    """Both encodings have identical addresses and branch destinations."""
    ins = {"op": "je", "pc": 0, "next": 5, "operands": [_VAR, _SMALL], "branch": _TRUE}
    with pytest.raises(ValueError, match="ambiguous"):
        assemble(3, ins)
    assert assemble(3, ins, branch_width=2) == bytes.fromhex("41 0a 02 80 01")
    assert assemble(3, ins, branch_width=1) == bytes.fromhex("c1 9f 0a 02 c1")


def test_inline():
    """Packed text is supplied independently and must terminate exactly once."""
    op = Op(0, 5, "print_text", text="abcd")
    text = bytes.fromhex("18 e8 a4 a5")
    assert encode(3, op, text=text) == b"\xb2" + text
    for bad in [b"", text[:2], text[::-1], text + text, text[:-1]]:
        with pytest.raises(ValueError):
            encode(3, op, text=bad)


@pytest.mark.parametrize(
    "version,op,expected",
    [
        (3, Op(0, 5, "call", (_CONST,), _STACK), "e0 3f 00 01 00"),
        (5, Op(0, 3, "call", (_LOCAL,), _GLOBAL, attrs={"form": "one"}), "a8 0f ff"),
        (
            5,
            Op(0, 5, "call", (_CONST, _GLOBAL), attrs={"form": "variable_two"}),
            "da 2f 00 01 ff",
        ),
        (5, Op(0, 5, "read_line", (_LOCAL, _GLOBAL), _STACK), "e4 af 0f ff 00"),
        (4, Op(0, 4, "read_line", (_LOCAL, _GLOBAL)), "e4 af 0f ff"),
        (3, Op(0, 3, "zero", (_STACK,), branch=Branch(False, None, 0, 8)), "a0 00 40"),
        (
            3,
            Op(
                0,
                4,
                "zero",
                (Location("const", 2, 8),),
                branch=Branch(True, 6, None, 16),
            ),
            "90 02 80 04",
        ),
    ],
)
def test_layout(version, op, expected):
    """Location boundaries and normalized names map back to physical encodings."""
    assert encode(version, op) == bytes.fromhex(expected)


@pytest.mark.parametrize(
    "op",
    [
        Op(0, 2, "call", (_GLOBAL,)),
        Op(0, 2, "ret", (_STACK,)),
        Op(0, 2, "return", (Location("local", 15, 8),)),
        Op(0, 2, "return", (Location("const", 1, 7),)),
        Op(0, 2, "zero", (_STACK,), branch=Branch(True, None, 2, 8)),
    ],
)
def test_invalid_layout(op):
    """Reject unsupported physical locations, ambiguous calls and nonboolean returns."""
    with pytest.raises(ValueError):
        encode(5, op)


@pytest.mark.parametrize(
    "changes",
    [
        {"op": "call_1n"},
        {"operands": [{"unknown": 0}]},
        {"operands": [{"small": 256}]},
        {"operands": []},
        {"op": "je"},
        {"op": "je", "operands": [_VAR] * 5},
        {"store": 0},
        {"branch": None},
        {"branch": {"when": 1, "to": 100}},
        {"branch": {"when": True, "to": 101}},
        {"branch": {"when": True, "to": 9000}},
    ],
)
def test_invalid_instruction(changes):
    """No truncation, false return targets or invalid versions."""
    ins = {"pc": 100, "next": 103, "op": "jz", "operands": [_VAR], "branch": _TRUE}
    with pytest.raises(ValueError):
        assemble(3, ins | changes)


def test_invalid_width():
    """Branch width is expressed in bytes in the raw interface."""
    with pytest.raises(ValueError, match="width"):
        assemble(
            3,
            {"pc": 0, "next": 3, "op": "jz", "operands": [_VAR], "branch": _TRUE},
            branch_width=8,
        )
