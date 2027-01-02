"""Bounded reference replay on the dezorkify virtual machine."""

from dataclasses import dataclass, field
import struct

import dezorkify as dz
import numpy as np

from ._ir import FP, FRAME, S3D, S3P, SB, SP, TEXT_PORT
from .corpus import STREAMS, Case, frame_bytes


@dataclass(frozen=True, slots=True)
class Result:
    """State at the stop PC in the provider's projection, and the ZSCII sent to the screen."""

    pc: int
    registers: bytes
    memory: bytes = field(repr=False)
    text: tuple[int, ...]
    steps: int


def _registers(case, top, frame):
    data = bytearray(case.registers)
    struct.pack_into("<I", data, SP.offset, top)
    struct.pack_into("<I", data, FP.offset, frame)
    return bytes(data)


def _zscii(text):
    return tuple(13 if char == "\n" else ord(char) for char in text)


def start(case: Case):
    """The machine before its first instruction, which has set the header."""
    program = dz.Program(case.story.data, compiled=False)
    return program.start(budget=0).states


def initial(case: Case) -> bytes:
    """The image a replay starts from."""
    return case.image(bytes(start(case).memory(0)))


def run(case: Case) -> Result:
    """Run to the stop PC, with the case's random draws, keys from its inputs."""
    options = {}
    if case.draws:
        options["draws"] = np.array([case.draws], dtype=np.uint16)
    turns = start(case).run(goal=dz.Goal.at(case.stop), budget=case.limit, **options)
    if turns.stop[0] != dz.Stop.GOAL or turns.pc[0] != case.stop:
        raise ValueError(f"{case.name} stopped at {turns.pc[0]:#x}: {turns.error(0)}")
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
    registers = _registers(case, at, frame)
    return Result(
        case.stop, registers, bytes(memory), _zscii(turns.text(0)), int(turns.steps[0])
    )


def project(case: Case, result) -> Result:
    """A replay's result without what the machine leaves undefined: memory above the stack,
    the working registers, and the ports of the host."""
    top, frame, base, streams = (
        struct.unpack_from("<I", result.registers, register.offset)[0]
        for register in (SP, FP, SB, S3P)
    )
    if (
        base != case.base + 4 * STREAMS
        or result.registers[S3D.offset]
        or streams != case.base
    ):
        raise ValueError("a replay must end with its memory streams closed")
    memory = result.memory[:top] + bytes(len(result.memory) - top)
    memory = memory[: case.base] + bytes(4 * STREAMS) + memory[base:]
    sent = [
        value
        for kind, port, value in result.ports
        if kind == "out" and port == TEXT_PORT
    ]
    text = tuple(high << 8 | low for high, low in zip(sent[::2], sent[1::2]))
    return Result(result.pc, _registers(case, top, frame), memory, text, result.steps)


__all__ = ["FRAME", "Result", "initial", "project", "run", "start"]
