"""Bounded replay on the dezorkify virtual machine and on the reference interpreter of the
contract, turn by turn."""

from dataclasses import dataclass, field
import struct

from deity_informant_ir import reference
import dezorkify as dz
import numpy as np

from ._ir import FP, FRAME, HOST, PC, PHASE, S3D, S3P, SB, SP
from .corpus import STREAMS, Case, frame_bytes
from .host import Host
from .provider import ZMachine


@dataclass(frozen=True, slots=True)
class Result:
    """State where a turn stops in the provider's projection, and the text of the turn in the
    lower window. ``waits`` is the instruction that stops for the host, if one does."""

    pc: int
    registers: bytes = field(repr=False)
    memory: bytes = field(repr=False)
    text: str
    waits: str | None
    steps: int


_STOPS = {dz.Stop.LINE: "line", dz.Stop.KEY: "key", dz.Stop.QUIT: "quit"}
_WAITS = {"sread": "line", "aread": "line", "read_char": "key", "quit": "quit"}


def _registers(case, top, frame):
    data = bytearray(case.registers)
    struct.pack_into("<I", data, SP.offset, top)
    struct.pack_into("<I", data, FP.offset, frame)
    return bytes(data)


def start(case: Case):
    """The machine before its first instruction, which has set the header."""
    program = dz.Program(case.story.data, compiled=False)
    return program.start(budget=0).states


def initial(case: Case) -> bytes:
    """The image a replay starts from."""
    return case.image(bytes(start(case).memory(0)))


def _state(case, turns):
    """A turn of the machine as the provider lays its state out."""
    states = turns.states
    memory = bytearray(case.image(bytes(states.memory(0))))
    at = frame = case.base + 4 * STREAMS
    caller = 0
    for item in states.frames(0):
        frame = at
        data = frame_bytes(
            item.resume,
            caller,
            item.store,
            item.arguments,
            local=item.locals,
            stack=item.stack,
        )
        memory[at : at + len(data)] = data
        caller, at = frame, at + len(data)
    stop = turns.stop[0]
    if stop not in _STOPS:
        raise ValueError(f"{case.name} stopped at {turns.pc[0]:#x}: {turns.error(0)}")
    return Result(
        int(turns.pc[0]),
        _registers(case, at, frame),
        bytes(memory),
        turns.text(0),
        _STOPS[stop],
        int(turns.steps[0]),
    )


def run(case: Case):
    """Each turn of the machine, to a wait for input or the end, with the case's lines, keys
    and random draws."""
    states, lines, keys, drawn = start(case), iter(case.lines), iter(case.keys), 0
    given = {}
    while given is not None:
        if case.draws:
            given["draws"] = np.array([case.draws[drawn:]], dtype=np.uint16)
        turns = states.run(budget=case.limit, **given)
        drawn += int(turns.draws[0])
        states, result = turns.states, _state(case, turns)
        yield result
        line = next(lines, None) if result.waits == "line" else None
        key = next(keys, None) if result.waits == "key" else None
        given = {"lines": [line]} if line is not None else {"key": key}
        given = None if line is None and key is None else given


def project(case: Case, result, text="", waits=None, steps=0) -> Result:
    """A replay's result without what the machine leaves undefined: memory above the stack
    and the working registers."""
    top, frame, base, streams = (
        struct.unpack_from("<I", result.registers, register.offset)[0]
        for register in (SP, FP, SB, S3P)
    )
    if base != case.base + 4 * STREAMS:
        raise ValueError("a replay keeps the base of its stack")
    open_ = result.registers[S3D.offset]
    if streams != case.base + 4 * open_:
        raise ValueError("a replay keeps a record of each open memory stream")
    memory = result.memory[:top] + bytes(len(result.memory) - top)
    memory = memory[: case.base] + bytes(4 * STREAMS) + memory[base:]
    pc = struct.unpack_from("<I", result.registers, PC.offset)[0]
    return Result(
        pc, _registers(case, top, frame), memory, text, _WAITS.get(waits), steps
    )


def replay(case: Case, execute=None):
    """Each turn of the provider under a host with the case's lines, keys and random draws.
    A run that starts inside an instruction completes one that was counted when it stopped.
    ``execute(memory, registers, entry, host)`` runs until the story stops for the host at
    ``HOST``, by default on the reference interpreter of the contract."""
    provider = ZMachine.of(case.story.version)
    host = Host(case.story.data, lines=case.lines, keys=case.keys, draws=case.draws)

    def interpret(memory, registers, entry, host):
        return reference.run(
            provider, memory, registers, entry, HOST, limit=case.steps, inputs=host
        )

    begin = state = initial(case), case.registers, case.entry
    text, steps = [], 0
    while state:
        host.fed = 0
        result = (execute or interpret)(*state, host)
        host.feed(result.ports)
        text, host.text = text + host.text, []
        steps += result.steps - bool(state[1][PHASE.offset])
        state = host.resume(result.memory, result.registers, begin)
        waits = state[3] if state else host.waits
        if state is None or waits in _WAITS:
            yield project(case, result, "".join(text), waits, steps)
            text, steps = [], 0
        state = state and state[:3]


__all__ = ["FRAME", "HOST", "Result", "initial", "project", "replay", "run", "start"]
