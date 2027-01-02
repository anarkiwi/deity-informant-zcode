"""Show where one story's first differing turn differs from the dezorkify machine."""

import argparse
from pathlib import Path

from story_opening import case_of, differs, turns

from deity_informant_zcode import reference


def main():
    """Print the differing fields of the first turn that differs, and its memory ranges."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("story", type=Path)
    parser.add_argument("--script", type=Path, help="a file with a line for each turn")
    parser.add_argument("--keys", type=int, default=8)
    parser.add_argument("--limit", type=int, default=2_000_000)
    args = parser.parse_args()
    lines = args.script.read_text(encoding="utf8").split("\n") if args.script else []
    case = case_of(
        args.story, tuple(filter(None, lines)), (32,) * args.keys, args.limit
    )
    both = zip(turns(reference.run(case)), turns(reference.replay(case)))
    for turn, (expected, found) in enumerate(both):
        different = differs(expected, found)
        if not different:
            continue
        print(f"turn {turn}: {', '.join(different)}")
        if "memory" in different:
            pairs = zip(expected.memory, found.memory)
            places = [at for at, (a, b) in enumerate(pairs) if a != b]
            for at in places[:32]:
                print(f"{at:#x}: {expected.memory[at]:#04x} {found.memory[at]:#04x}")
            print(
                len(places), "bytes, static memory from", hex(case.story.data[14] << 8)
            )
        if "text" in different:
            print(repr(expected.text[-200:]), repr(found.text[-200:]), sep="\n")
        return
    print("same")


if __name__ == "__main__":
    main()
