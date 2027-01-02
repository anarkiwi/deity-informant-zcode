"""Compare whole-program dispatch facts with and without decoder assumptions."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from llvm_irbridge import MLIR, Pass, Toolchain
from tqdm import tqdm

from .backend import decode


def _index(report):
    index = {}
    for routine in report["routines"]:
        for pc, *entries in routine["code"]:
            for position, entry in enumerate(entries):
                key = routine.get("address"), pc, position
                if key in index:
                    raise ValueError("duplicate operation key")
                index[key] = report["facts"][entry]
    return index


def compare(digest, strict, proposed):
    """Keep assumption-dependent facts separate even if individually necessary sets are empty."""
    if strict["options"]["assume"] or strict["assumes"]:
        raise ValueError("assumptions in strict analysis")
    if not proposed["options"]["basis"]:
        raise ValueError("missing dependency analysis")
    if any(r["story"]["sha256"] != digest for r in (strict, proposed)):
        raise ValueError("analysis image mismatch")
    baseline, conditional = map(_index, (strict, proposed))
    if baseline.keys() != conditional.keys():
        raise ValueError("operation inventory mismatch")
    sites = []
    obligations = []
    for key, op in baseline.items():
        other = conditional[key]
        if op["name"] != other["name"]:
            raise ValueError("operation mismatch")
        origin = {"routine": key[0], "pc": key[1], "position": key[2]}
        if op["name"] == "z.dispatch":
            needs = proposed["needs"][other["needs"]] if "needs" in other else None
            sites.append(
                {
                    **origin,
                    "strict": op.get("targets"),
                    "conditional": other.get("targets"),
                    "dependencies": needs,
                    "assumed": other.get("assumes", []),
                }
            )
        if "apart" in other or "ends" in other:
            obligations.append(
                {
                    **origin,
                    "operation": op["name"],
                    "ends": other.get("ends", []),
                    "apart": [proposed["values"][i] for i in other.get("apart", [])],
                }
            )
    return {"sha256": digest, "sites": sites, "memory": obligations}


def audit(tools, story, decoder):
    """Analyze a story strictly and with tracked assumptions, then compare the facts."""
    raw = decode(story, decoder)
    results = []
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "facts.json"
        for options in tqdm(({"assume": ""}, {"basis": True}), unit="analysis"):
            step = Pass("z-analyze", closed=True, facts=path, **options)
            MLIR.module(MLIR.function("mem2reg"), step).run(tools, raw)
            results.append(json.loads(path.read_bytes()))
            path.unlink()
    return compare(sha256(story.read_bytes()).hexdigest(), results[0], results[1])


def main():
    """Write the dispatch audit of a story file as JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("story", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--z", type=Path, required=True)
    parser.add_argument("--decoder", default="dezorkify")
    args = parser.parse_args()
    tools = Toolchain.resolve(["mlir-opt"], major=22, plugins=[args.z])
    report = audit(tools, args.story, args.decoder)
    with args.output.open("x", encoding="utf8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
