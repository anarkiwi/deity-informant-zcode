"""Run the opening of each story from IR effects and compare its text with dezorkify's.

A story runs in main Deity Informant's flat program from its first instruction to the first
instruction without effects, which is its first read of input. The reference is the text that
the dezorkify machine prints before its first prompt.
"""

import argparse
from collections import Counter
from pathlib import Path

import dezorkify as dz
from deity_informant.portable import Program
from tqdm import tqdm

from deity_informant_zcode import ZMachine, reference
from deity_informant_zcode.corpus import Case, Story
from deity_informant_zcode.provider import VERSIONS

SUFFIXES = {f".z{version}" for version in VERSIONS}


def opening(path, limit):
    """How the opening of one story ended, and whether it printed the reference's text, a
    start of it, or other text. A host answer that the run lacks ends it."""
    data = path.read_bytes()
    case = Case(
        path.name, Story(data, {}, data[0]), 0, limit=limit, stack_bytes=1 << 16
    )
    provider = ZMachine.of(data[0])
    flat = Program(
        provider,
        register_bytes=provider.register_bytes,
        fetch_bytes=provider.fetch_bytes,
        address_bits=provider.address_bits,
        memory_bytes=len(case.image()),
    )
    sent = []

    def observe(_site, access, address, value):
        if access is not None and access.role == "port" and address == 0:
            sent.append(value)

    try:
        flat.run(
            reference.initial(case),
            case.registers,
            case.entry,
            0,
            limit=limit,
            discover=True,
            observe=observe,
        )
        end = "quit"
    except NotImplementedError as error:
        end = str(error).rsplit(" ", 1)[-1]
    except (TimeoutError, ValueError) as error:
        end = f"{type(error).__name__}: {error}"
    turns = dz.Program(data, compiled=False).start()
    expected = [13 if char == "\n" else ord(char) for char in turns.text(0)]
    printed = [high << 8 | low for high, low in zip(sent[::2], sent[1::2])]
    if printed == expected:
        return end, "whole text"
    return end, "start of text" if printed == expected[: len(printed)] else "other text"


def main():
    """Compare the openings of the stories in directories from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stories", type=Path, nargs="+")
    parser.add_argument("--limit", type=int, default=2_000_000)
    args = parser.parse_args()
    paths = sorted(
        p for root in args.stories for p in root.rglob("*") if p.suffix in SUFFIXES
    )
    found = Counter()
    for path in tqdm(paths, unit="story"):
        end, text = opening(path, args.limit)
        found[f"{text}, ended by {end}"] += 1
        if text == "other text":
            tqdm.write(f"{path.parent.name}/{path.name}: {end}")
    for name, count in sorted(found.items()):
        print(count, name)


if __name__ == "__main__":
    main()
