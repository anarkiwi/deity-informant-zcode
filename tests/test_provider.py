"""The shape of single instructions' effects, and the host port protocol."""

from deity_informant_ir import Address, Opcode as O, Site, reference
from deity_informant_ir.provider import Truncated
from deity_informant_ir.testing import conform
import dezorkify as dz
import pytest

from deity_informant_zcode import Z3, Z5, Z8, ZMachine
from deity_informant_zcode.corpus import Case, V, ins, label, story
from deity_informant_zcode.host import Host
from deity_informant_zcode.provider import BYTES, NAMES, VERSIONS, WORDS

from .cases import cases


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


def test_calls_save_where_they_return_to():
    """Calls are direct where the entry is known, and save where they return to."""
    direct = lift(Z5, [0x8F, 0x01, 0x00])
    assert direct.operations[-1].opcode == O.CALL and direct.operations[-1].aux == 0x401
    assert direct.operations[-1].inputs[0].offset == 0x503
    assert lift(Z8, [0x8F, 0x01, 0x00]).operations[-1].aux == 0x801
    for kind, code in ((Z3, [0xE0, 0x3F, 0x01, 0x00, 0x00]), (Z5, [0xAF, 0x01])):
        last = lift(kind, code).operations[-1]
        assert last.opcode == O.CALLIND and last.inputs[1].offset == 0x500 + len(code)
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


def test_inline_text_is_data_of_its_instruction():
    """Inline text is spanned, read through the bus and left by a computed transfer."""
    found = lift(Z3, [0xB2, 0x11, 0xAA, 0x94, 0xA5, 0xB0])
    assert sum(span.length for span in found.bytes) == 5
    assert [a.direction for a in found.accesses].count("fetch") == 1
    assert found.operations[-1].opcode == O.BRANCHIND
    with pytest.raises(Truncated):
        lift(Z3, [0xB2, 0x11, 0xAA, 0x14])


@pytest.mark.parametrize("code", [[], [0xE0], [0x14, 2], [0xA0, 0x10], [0xBE, 2]])
def test_truncated_instructions_are_refused(code):
    """Truncated instructions are refused."""
    with pytest.raises(Truncated):
        lift(Z5, code)


def test_undefined_and_incomplete_instructions_are_refused():
    """Undefined and incomplete instructions are refused."""
    with pytest.raises(ValueError, match="undefined opcode ZERO:14 in version 3"):
        lift(Z3, [0xBE])
    assert len(lift(ZMachine.of(4), [0xBE, 0x15, 0xFF]).operations) == 2
    with pytest.raises(ValueError, match="undefined opcode"):
        lift(Z5, [0xBE, 0x1E, 0xFF])
    with pytest.raises(ValueError, match="missing operand"):
        lift(Z5, [0xFD, 0x7F, 1])
    with pytest.raises(ValueError, match="PC outside"):
        lift(Z3, [0xB4], pc=1 << 24)


def test_versions():
    """Versions."""
    assert ZMachine.of(8) is Z8 and Z8.name == "zcode8"
    with pytest.raises(ValueError, match="unsupported Z-machine version 6"):
        ZMachine.of(6)
    assert Z3.register_bytes == 4 * len(NAMES) + 2 * len(WORDS) + len(BYTES) + 8


def _encodings():
    """The exact bytes of every instruction of the synthetic stories."""
    for version in VERSIONS:
        for case in cases(version):
            data = case.story.data
            for routine in dz.Program(data, compiled=False).disasm()["routines"]:
                for code in routine["code"]:
                    yield version, code["pc"], data[code["pc"] : code["next"]]


@pytest.mark.parametrize("version", VERSIONS)
def test_provider_conforms_to_the_contract(version):
    """Every instruction of the synthetic stories keeps the contract."""
    found = {(pc, data) for kind, pc, data in _encodings() if kind == version}
    seen = conform(ZMachine.of(version), sorted(found))
    assert {"LOAD", "STORE", "SKIP", "REPEAT", "CALLIND", "RETURN"} <= set(seen)
    assert ("CALL" in seen) == (version in (5, 8)) and "CALLOTHER" not in seen


def _run(version, items, inputs=b""):
    built = story(version, [label("main"), *items, ins("quit")], data=bytes(8))
    case = Case("host", built)
    provider = ZMachine.of(version)
    result = reference.run(
        provider, case.image(), case.registers, case.entry, 0, limit=99, inputs=inputs
    )
    at = built["globals"]
    words = [
        int.from_bytes(result.memory[at + 2 * i : at + 2 * i + 2], "big")
        for i in range(4)
    ]
    return result, words, built


def test_host_instructions_send_a_count_and_words_and_read_a_word():
    """Host instructions send a count and words and read a word."""
    items = [ins("set_font", 4, store=17), ins("set_cursor", 2, V(17))]
    result, words, _ = _run(5, items, bytes([0x12, 0x34]))
    assert words[1] == 0x1234
    assert result.ports[:-1] == (
        *(("out", 0x104, value) for value in (1, 0, 4)),
        ("in", 0x104, 0x12),
        ("in", 0x104, 0x34),
        *(("out", 0xEF, value) for value in (2, 0, 2, 0x12, 0x34)),
    )


def test_get_cursor_stores_the_row_and_column_the_host_answers():
    """Get cursor stores the row and column the host answers."""
    result, _, built = _run(
        5, [ins("get_cursor", built_data := 0x40 + 480)], bytes([0, 7, 0, 9])
    )
    assert built["objects"] == built_data
    assert result.memory[built_data : built_data + 4] == bytes([0, 7, 0, 9])
    assert [kind for kind, _, _ in result.ports] == ["out"] * 3 + ["in"] * 4 + ["out"]


def test_an_instruction_that_waits_stops_with_its_address():
    """A waiting instruction asks, stops at address zero and reads its answer when resumed."""
    result, _, built = _run(5, [ins("print_char", 0x41), ins("read_char", 1, store=16)])
    assert result.ports == (
        ("out", 0, 0),
        ("out", 0, 0x41),
        *(("out", 0xF6, value) for value in (1, 0, 1)),
    )
    assert result.pc == 0 and result.steps == 2
    waiting = int.from_bytes(result.registers[24:28], "little")
    assert waiting == built["main"] + 3
    resumed = reference.run(
        Z5, result.memory, result.registers, waiting, 0, limit=9, inputs=bytes([0, 66])
    )
    assert resumed.memory[built["globals"] + 1] == 66 and resumed.steps == 2
    assert resumed.ports[-1] == ("out", 0xBA, 0)


def test_host_without_an_answer():
    """A host gives no byte where a script is over, and ends the story for a save it
    cannot name."""
    host = Host(bytes([5, *bytes(63)]))
    for port, request in ((0xE7, (1, 0, 9)), (0xEB, (1, 0, 1)), (0xEF, (1, 0, 4))):
        for value in request:
            host.write(port, value)
    assert host.screen.cursor[1] == [4, 1]
    assert host.read() is None and host.char(300) == "\ufffd"
    assert host.zscii("Ä") == 155 and host.zscii("\u03a9") == ord("?")
    host.waits = "quit"
    registers = bytes(Z5.register_bytes)
    assert host.resume(b"", registers, (b"", registers, 0)) is None
