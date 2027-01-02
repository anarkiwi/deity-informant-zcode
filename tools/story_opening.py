"""Run the opening of each story from IR effects and compare its text with dezorkify's.

A story runs in main Deity Informant's flat program from its first instruction to the first
instruction without effects, which is its first read of input. The reference is the text that
the dezorkify machine prints in the lower window before its first prompt.
"""

import argparse
import struct
from collections import Counter
from pathlib import Path

import dezorkify as dz
from deity_informant.portable import Program
from tqdm import tqdm

from deity_informant_zcode import ZMachine, reference
from deity_informant_zcode.corpus import Case, Story
from deity_informant_zcode.provider import TABLE_PORT, TEXT_PORT, VERSIONS

SET_WINDOW = 0xEB
OUTPUT_STREAM = 0xF3
DEFAULT = "äöüÄÖÜß»«ëïÿËÏáéíóúýÁÉÍÓÚÝàèìòùÀÈÌÒÙâêîôûÂÊÎÔÛåÅøØãñõÃÑÕæÆçÇþðÞÐ£œŒ¡¿"
SUFFIXES = {f".z{version}" for version in VERSIONS}


def unicode(data):
    """The characters of ZSCII 155 and up: the story's Unicode table or the standard one."""
    extension = int.from_bytes(data[0x36:0x38], "big") if data[0] >= 5 else 0
    words = int.from_bytes(data[extension : extension + 2], "big") if extension else 0
    table = (
        int.from_bytes(data[extension + 6 : extension + 8], "big") if words >= 3 else 0
    )
    if not table:
        return DEFAULT
    codes = struct.unpack_from(f">{data[table]}H", data, table + 1)
    return "".join(map(chr, codes))


def screen(sent, extra):
    """The text written to port 0 while the host has the lower window and stream 1 selected."""
    printed, window, shown, values = [], 0, True, iter(sent)
    for port, first in values:
        if port in (TEXT_PORT, TABLE_PORT):
            code = first << 8 | next(values)[1]
            if shown and not window and port == TEXT_PORT:
                printed.append(extra[code - 155] if code >= 155 else chr(code))
            continue
        words = [next(values)[1] << 8 | next(values)[1] for _ in range(first)]
        if port == SET_WINDOW:
            window = words[0]
        elif port == OUTPUT_STREAM and words[0] in (1, 0xFFFF):
            shown = words[0] == 1
    return "".join(printed).replace("\r", "\n")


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
        if access is not None and access.role == "port":
            sent.append((address, value))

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
    except TimeoutError:
        end = "the instruction limit"
    except ValueError as error:
        end = f"{error} from port {sent[-1][0]:#x}"
    turns = dz.Program(data, compiled=False).start()
    expected, printed = turns.text(0), screen(sent, unicode(data))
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
