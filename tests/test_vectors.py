"""Every opcode class of every version, executed from IR effects against the dezorkify VM."""

import pytest

from deity_informant_zcode import reference
from deity_informant_zcode.provider import VERSIONS

from .cases import cases
from .replay import arguments, program, state

CASES = [case for version in VERSIONS for case in cases(version)]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_effects_match_the_reference_machine(case):
    """Effects match the reference machine."""
    expected = reference.run(case)
    flat = program(case)
    result = flat.run(
        *arguments(case), limit=case.limit, inputs=case.inputs, discover=True
    )
    assert state(reference.project(case, result)) == state(expected)
    assert result.steps >= expected.steps


def test_each_class_covers_every_version_it_exists_in():
    """Each class covers every version it exists in."""
    names = {case.name.rsplit("-", 2)[0] for case in CASES}
    assert names == {group.__name__ for group in cases.__globals__["CLASSES"]}
    assert {case.story.version for case in CASES} == set(VERSIONS)
