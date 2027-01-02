"""Every opcode class of every version, executed from IR effects against the dezorkify VM."""

import pytest

from deity_informant_zcode import reference
from deity_informant_zcode.provider import VERSIONS

from .cases import cases

CASES = [case for version in VERSIONS for case in cases(version)]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_effects_match_the_reference_machine(case):
    """Each turn ends in the state, with the text and after the instructions of the machine."""
    expected, found = list(reference.run(case)), list(reference.replay(case))
    assert found == expected


def test_each_class_covers_every_version_it_exists_in():
    """Each class covers every version it exists in."""
    names = {case.name.rsplit("-", 2)[0] for case in CASES}
    assert names == {group.__name__ for group in cases.__globals__["CLASSES"]}
    assert {case.story.version for case in CASES} == set(VERSIONS)
