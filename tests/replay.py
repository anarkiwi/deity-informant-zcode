"""Run corpus cases through the flat program of main Deity Informant."""

from deity_informant.portable import Program

from deity_informant_zcode import ZMachine, reference


def program(case):
    """A flat program of main Deity Informant over the provider of a case."""
    provider = ZMachine.of(case.story.version)
    return Program(
        provider,
        register_bytes=provider.register_bytes,
        fetch_bytes=provider.fetch_bytes,
        address_bits=provider.address_bits,
        memory_bytes=len(case.image()),
    )


def arguments(case):
    """The image, registers, entry and stop of a replay."""
    return reference.initial(case), case.registers, case.entry, case.stop


def state(result):
    """What a replay and the reference must agree on."""
    return result.pc, result.registers, result.memory, result.text
