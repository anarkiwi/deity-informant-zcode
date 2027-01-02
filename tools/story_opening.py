"""Play each story from IR effects and on the dezorkify machine, and compare every turn.

A story runs on the reference interpreter of the contract under the provider's host, with the
lines of a script, a key for each prompt that takes one and random draws that both sides share.
A turn ends where the story waits for input or quits. Its state, its text in the lower window
and its count of instructions must be those of the machine.
"""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import fields
from functools import partial
from itertools import zip_longest
from pathlib import Path

import numpy as np
from tqdm import tqdm

from deity_informant_zcode import reference
from deity_informant_zcode.corpus import Case, Story
from deity_informant_zcode.provider import VERSIONS

SUFFIXES = {f".z{version}" for version in VERSIONS}


def turns(run):
    """The turns of a run, then the error that ended it if one did."""
    try:
        yield from run
    except Exception as error:  # pylint: disable=broad-exception-caught
        yield f"{type(error).__name__}: {error}"


def differs(expected, found):
    """The fields in which two turns differ."""
    if isinstance(expected, str) or isinstance(found, str):
        return [] if isinstance(expected, str) else [f"error: {found}"]
    if expected is None or found is None:
        return ["turns"]
    return [
        field.name
        for field in fields(expected)
        if getattr(expected, field.name) != getattr(found, field.name)
    ]


def case_of(path, lines, keys, limit):
    """A story with a script and random draws that the machine and the host share."""
    data = path.read_bytes()
    draws = np.random.default_rng(0).integers(0, 1 << 16, 4096, dtype=np.uint16)
    return Case(
        path.name,
        Story(data, {}, data[0]),
        lines=lines,
        keys=keys,
        draws=tuple(map(int, draws)),
        limit=limit,
        stack_bytes=1 << 16,
    )


def play(path, lines, keys, limit):
    """How many turns of one story agree, how the machine ended it and where the provider
    first differs from the machine."""
    case = case_of(path, lines, keys, limit)
    same, end = 0, "the end of the script"
    both = zip_longest(turns(reference.run(case)), turns(reference.replay(case)))
    for expected, found in both:
        different = differs(expected, found)
        if different:
            return same, end, f"turn {same}: {', '.join(different)}"
        if isinstance(expected, str):
            return same, expected.rsplit(": ", 1)[-1], None
        same += 1
        end = "quit" if expected.waits == "quit" else end
    return same, end, None


def main():
    """Compare the stories in directories from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stories", type=Path, nargs="+")
    parser.add_argument("--script", type=Path, help="a file with a line for each turn")
    parser.add_argument("--turns", type=int, help="use this many lines of the script")
    parser.add_argument(
        "--keys", type=int, default=8, help="answer this many key prompts"
    )
    parser.add_argument("--limit", type=int, default=2_000_000)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    lines = args.script.read_text(encoding="utf8").split("\n") if args.script else []
    lines = tuple(line for line in lines if line)[: args.turns]
    paths = sorted(
        p for root in args.stories for p in root.rglob("*") if p.suffix in SUFFIXES
    )
    job = partial(play, lines=lines, keys=(32,) * args.keys, limit=args.limit)
    found, total = Counter(), 0
    with ProcessPoolExecutor(args.jobs) as pool:
        rows = zip(paths, tqdm(pool.map(job, paths), total=len(paths), unit="story"))
        for path, (same, end, different) in rows:
            total += same
            found["differing" if different else f"same, ended by {end}"] += 1
            if different:
                tqdm.write(f"{path.parent.name}/{path.name}: {different}")
    for name, count in sorted(found.items()):
        print(count, name)
    print(len(paths), "stories,", total, "turns compared")


if __name__ == "__main__":
    main()
