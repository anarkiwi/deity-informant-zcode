"""Main Deity Informant's lift of the provider's effects: graph, execution, MLIR and C."""

from dataclasses import dataclass

import deity_informant_ir as ir
from deity_informant.portable import Batch
from deity_informant.portable_replay import compiled
from deity_informant_emitc import emit
import pytest

from deity_informant_zcode import reference
from deity_informant_zcode.provider import VERSIONS

from .cases import cases
from .replay import arguments, program, state

CASES = [case for version in VERSIONS for case in cases(version)]


@dataclass(frozen=True)
class Call:
    """One bounded call in the shape a batch of the flat program takes."""

    name: str
    memory: bytes
    registers: bytes
    entry: int
    stop: int
    limit: int
    inputs: bytes


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_compiled_c_matches_the_reference_machine(case):
    """Compiled c matches the reference machine."""
    flat = program(case)
    args = arguments(case)
    flat.discover(args[0], [case.entry], stops=[case.stop])
    options = {"limit": case.limit, "inputs": case.inputs}
    expected = flat.run(*args, **options, discover=True)
    assert state(reference.project(case, expected)) == state(reference.run(case))
    with compiled(flat) as runner:
        assert runner.run(*args, **options) == expected


@pytest.mark.parametrize("version", VERSIONS)
def test_discovered_graph_round_trips_with_observations(version):
    """Discovered graph round trips with observations."""
    case = next(cases(version))
    flat = program(case)
    memory = arguments(case)[0]
    graph = flat.discover(memory, [case.entry], stops=[case.stop])
    sites = {instruction.site.pc.offset for instruction in graph.instructions}
    assert case.entry in sites and case.stop not in sites
    assert all(edge.target or edge.reason for edge in graph.edges)
    call = Call(
        case.name, memory, case.registers, case.entry, case.stop, case.limit, b""
    )
    wire = ir.encode(Batch(flat, flat.provider.name, [call]).snapshot())
    snapshot = ir.decode(wire)
    assert snapshot.scope.cpu == f"zcode{version}"
    assert {i.site for i in snapshot.graph.instructions} >= {
        i.site for i in graph.instructions
    }
    translation = emit(flat.mlir())
    assert "di_step" in translation.source and "port_write" in translation.source


def test_static_calls_are_discovered_from_version_5():
    """Static calls are discovered from version 5."""
    found = {}
    for version in (3, 5):
        case = next(c for c in cases(version) if c.name.startswith("calls-0"))
        flat = program(case)
        flat.discover(arguments(case)[0], [case.entry], stops=[case.stop])
        found[version] = len(flat.blocks)
    assert found[3] == 1 < found[5]
