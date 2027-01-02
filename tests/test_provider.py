"""The shape of single instructions' effects, and the host port protocol."""

from deity_informant_ir import Address, Opcode as O, Site
import pytest

from deity_informant_zcode import Z3, Z5, Z8, ZMachine
from deity_informant_zcode.corpus import Case, V, ins, label, story
from deity_informant_zcode.provider import BYTES, NAMES, WORDS

from .replay import program


def lift(kind, code, pc=0x500):
    """The effects of one instruction at a fixed site."""
    return kind.effects(Site(Address("m", pc), "flat", 2), bytes(code))


def test_site_spans_and_fetches_cover_the_instruction():
    """Site spans and fetches cover the instruction."""
    found = lift(Z3, [0x14, 2, 3, 0x10, 0xFF])
    assert found.site == Site(Address("m", 0x500), "flat", 2)
    assert [(span.start.offset, span.length) for span in found.bytes] == [(0x500, 4)]
    fetches = [access for access in found.accesses if access.direction == "fetch"]
    assert [access.role for access in fetches] == [
        "opcode",
        "operand",
        "operand",
        "operand",
    ]
    assert [access.address.offset for access in fetches] == [0x500, 0x501, 0x502, 0x503]
    assert found.operations[-1].opcode == O.BRANCH and found.operations[-1].aux == 0x504
    add = found.operations[0]
    assert add.opcode == O.INT_ADD and [v.offset for v in add.inputs] == [2, 3]
    assert add.inputs[1].origins == (Address("m", 0x502),)


def test_large_constants_keep_their_bytes_low_first():
    """Large constants keep their bytes low first."""
    found = lift(Z5, [0xD4, 0x4F, 0x10, 0x12, 0x34, 0x00])
    value = next(v for op in found.operations for v in op.inputs if v.offset == 0x1234)
    assert value.origins == (Address("m", 0x504), Address("m", 0x503))


def test_branches_target_an_address_or_return():
    """Branches target an address or return."""
    taken = lift(Z3, [0xA0, 0x10, 0xC5])
    assert [op.aux for op in taken.operations if op.opcode == O.CBRANCH] == [
        0x503 + 5 - 2
    ]
    far = lift(Z3, [0xA0, 0x10, 0x3F, 0xFE])
    assert [op.aux for op in far.operations if op.opcode == O.CBRANCH] == [
        0x504 - 2 - 2
    ]
    returning = lift(Z3, [0xA0, 0x10, 0xC1])
    assert returning.operations[-1].opcode == O.RETURN
    assert [op.aux for op in returning.operations if op.opcode == O.CBRANCH] == [0x503]


def test_calls_are_direct_where_the_entry_is_known():
    """Calls are direct where the entry is known."""
    direct = lift(Z5, [0x8F, 0x01, 0x00])
    assert direct.operations[-1].opcode == O.CALL and direct.operations[-1].aux == 0x401
    assert direct.operations[-1].inputs[0].offset == 0x503
    assert lift(Z8, [0x8F, 0x01, 0x00]).operations[-1].aux == 0x801
    assert lift(Z3, [0xE0, 0x3F, 0x01, 0x00, 0x00]).operations[-1].opcode == O.BRANCHIND
    assert lift(Z5, [0xAF, 0x01]).operations[-1].opcode == O.BRANCHIND
    nothing = lift(Z5, [0x8F, 0x00, 0x00])
    assert nothing.operations[-1].opcode == O.BRANCH and len(nothing.operations) == 1


def test_jumps_and_quit():
    """Jumps and quit."""
    assert lift(Z3, [0x8C, 0xFF, 0xFE]).operations[-1].aux == 0x503 - 2 - 2
    assert lift(Z3, [0xAC, 0x01]).operations[-1].opcode == O.BRANCHIND
    quit_ = lift(Z3, [0xBA])
    assert quit_.operations[-1].aux == 0
    (port,) = [access for access in quit_.accesses if access.role == "port"]
    assert port.base == Address("io", 0xBA) and port.direction == "write"


def test_inline_text_belongs_to_its_instruction():
    """Inline text belongs to its instruction."""
    found = lift(Z3, [0xB2, 0x11, 0xAA, 0x94, 0xA5, 0xB0])
    assert sum(span.length for span in found.bytes) == 5
    with pytest.raises(ValueError, match="truncated"):
        lift(Z3, [0xB2, 0x11, 0xAA, 0x14])


@pytest.mark.parametrize("code", [[], [0xE0], [0x14, 2], [0xA0, 0x10], [0xBE, 2]])
def test_truncated_instructions_are_refused(code):
    """Truncated instructions are refused."""
    with pytest.raises(ValueError, match="truncated"):
        lift(Z5, code)


def test_undefined_and_unsupported_instructions_differ():
    """Undefined and unsupported instructions differ."""
    with pytest.raises(ValueError, match="undefined opcode ZERO:14 in version 3"):
        lift(Z3, [0xBE])
    assert len(lift(ZMachine.of(4), [0xBE, 0x15, 0xFF]).operations) == 2
    with pytest.raises(ValueError, match="undefined opcode"):
        lift(Z5, [0xBE, 0x1E, 0xFF])
    for kind, code in (
        (Z3, [0xE4, 0x0F, 1, 2, 3, 4]),
        (Z5, [0xFB, 0x0F, 1, 2, 3, 4]),
        (Z3, [0xB7]),
    ):
        with pytest.raises(
            NotImplementedError, match="unsupported Z-machine instruction"
        ):
            lift(kind, code)
    with pytest.raises(ValueError, match="PC outside"):
        lift(Z3, [0xB4], pc=1 << 24)


def test_versions():
    """Versions."""
    assert ZMachine.of(8) is Z8 and Z8.name == "zcode8"
    with pytest.raises(ValueError, match="unsupported Z-machine version 6"):
        ZMachine.of(6)
    assert Z3.register_bytes == 4 * len(NAMES) + 2 * len(WORDS) + len(BYTES)


def _run(version, items, inputs):
    built = story(
        version, [label("main"), *items, label("stop"), ins("quit")], data=bytes(8)
    )
    case = Case("host", built, built["stop"], inputs=inputs)
    result = program(case).run(
        case.image(),
        case.registers,
        case.entry,
        case.stop,
        limit=100,
        inputs=inputs,
        discover=True,
    )
    at = built["globals"]
    words = [
        int.from_bytes(result.memory[at + 2 * i : at + 2 * i + 2], "big")
        for i in range(4)
    ]
    return result, words, built


def test_host_instructions_send_a_count_and_words_and_read_a_word():
    """Host instructions send a count and words and read a word."""
    items = [
        ins("read_char", 1, store=16),
        ins("set_font", 4, store=17),
        ins("set_cursor", 2, V(16)),
    ]
    result, words, _ = _run(5, items, bytes([0, 0x41, 0x12, 0x34]))
    assert words[:2] == [0x41, 0x1234]
    assert result.ports == (
        *(("out", 0xF6, value) for value in (1, 0, 1)),
        ("in", 0xF6, 0),
        ("in", 0xF6, 0x41),
        *(("out", 0x104, value) for value in (1, 0, 4)),
        ("in", 0x104, 0x12),
        ("in", 0x104, 0x34),
        *(("out", 0xEF, value) for value in (2, 0, 2, 0, 0x41)),
    )


def test_get_cursor_stores_the_row_and_column_the_host_answers():
    """Get cursor stores the row and column the host answers."""
    result, _, built = _run(
        5, [ins("get_cursor", built_data := 0x40 + 480)], bytes([0, 7, 0, 9])
    )
    assert built["objects"] == built_data
    assert result.memory[built_data : built_data + 4] == bytes([0, 7, 0, 9])
    assert [kind for kind, _, _ in result.ports] == ["out"] * 3 + ["in"] * 4


def test_quit_writes_its_port_and_leaves_for_address_zero():
    """Quit writes its port and leaves for address zero."""
    built = story(3, [label("main"), ins("print_char", 0x41), ins("quit")])
    case = Case("quit", built, 0)
    result = program(case).run(
        case.image(), case.registers, case.entry, 0, limit=9, discover=True
    )
    assert result.ports == (("out", 0, 0), ("out", 0, 0x41), ("out", 0xBA, 0))
    assert result.pc == 0 and result.steps == 2
