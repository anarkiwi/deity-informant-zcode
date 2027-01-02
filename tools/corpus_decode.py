"""Decode every instruction that dezorkify disassembles in a directory of stories.

Each instruction becomes effects, or is counted under its opcode as unsupported. An instruction
whose effects disagree with the disassembly about its name or length is a mismatch.
"""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path

import dezorkify as dz
from deity_informant_ir import Address, Site
from tqdm import tqdm

from deity_informant_zcode import ZMachine
from deity_informant_zcode.provider import VERSIONS

SUFFIXES = {f".z{version}" for version in range(1, 9)}


def survey(path):
    """Counts for one story: instructions, effects, operations, and what failed by opcode."""
    data = path.read_bytes()
    found = Counter(stories=1)
    if data[0] not in VERSIONS:
        return Counter({f"version {data[0]} stories": 1})
    provider = ZMachine.of(data[0])
    code = [
        ins
        for routine in dz.Program(data, compiled=False).disasm()["routines"]
        for ins in routine["code"]
    ]
    found[f"version {data[0]} instructions"] = len(code)
    for ins in code:
        pc, size = ins["pc"], ins["next"] - ins["pc"]
        found["longest"] = max(found["longest"], size)
        try:
            effects = provider.effects(
                Site(Address("m", pc), "flat", 0), data[pc : pc + provider.fetch_bytes]
            )
        except NotImplementedError:
            found[f"unsupported {ins['op']}"] += 1
            continue
        except ValueError as error:
            found[f"error {ins['op']}: {error}"] += 1
            continue
        found["effects"] += 1
        found["operations"] += len(effects.operations)
        if sum(span.length for span in effects.bytes) != size:
            found[f"mismatch {ins['op']}"] += 1
    return found


def merge(rows):
    """Sum the counts of stories and keep the longest instruction."""
    total = Counter()
    for row in rows:
        longest = max(total["longest"], row["longest"])
        total.update(row)
        total["longest"] = longest
    return total


def main():
    """Survey the stories in directories from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "stories", type=Path, nargs="+", help="directories searched for .z1 to .z8"
    )
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--report", type=Path, help="write the counts as JSON")
    args = parser.parse_args()
    paths = sorted(
        p for root in args.stories for p in root.rglob("*") if p.suffix in SUFFIXES
    )
    with ProcessPoolExecutor(args.jobs) as pool:
        total = merge(tqdm(pool.map(survey, paths), total=len(paths), unit="story"))
    text = json.dumps(dict(sorted(total.items())), indent=1)
    if args.report:
        args.report.write_text(text)
    print(text)


if __name__ == "__main__":
    main()
