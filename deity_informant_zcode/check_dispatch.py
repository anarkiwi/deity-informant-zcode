"""Independently check open packed-call switches against a fresh story decode."""

import argparse
from collections import Counter
import json
from pathlib import Path

from llvm_irbridge import Toolchain, ir
from tqdm import tqdm

from .backend import decode, promote
from .provider import story_image


def _expect(ok, detail):
    if not ok:
        raise ValueError(f"dispatch mismatch: {detail}")


def _terms(data):
    """Return the packed-key shift, routine base and first immutable address."""
    version = data[0]
    shift = {3: 1, 4: 2, 5: 2, 6: 2, 7: 2, 8: 3}[version]
    base = int.from_bytes(data[40:42], "big") << 3 if version in (6, 7) else 0
    return shift, base, int.from_bytes(data[14:16], "big")


def _check_call(passed, original, data, params):
    """Compare the arguments a case passes with the routine header's convention."""
    version = data[0]
    address = original.int_prop("z.address")
    given = len(params)
    count = min(data[address], 3 if version == 3 else 7)
    _expect(
        data[address] <= 15 and len(original.regions[0][0].args) == count,
        "local count",
    )
    wanted = params[:count]
    for i in range(given, count):
        pos = address + 1 + i * 2
        wanted.append(int.from_bytes(data[pos : pos + 2], "big") if version <= 4 else 0)
    if any(op.name == "z.arguments" for op in original.walk()):
        wanted.insert(0, given)
    _expect(passed == wanted, "arguments")


def _check_complete(actual, originals, data):
    """Require a case for every routine whose address a packed key can name."""
    shift, base, immutable = _terms(data)
    for address, original in originals.items():
        key = (address - base) >> shift
        if (
            immutable <= address < len(data)
            and 0 < key <= 65535
            and base + (key << shift) == address
        ):
            _expect(
                actual.get(str(key)) == original.prop("sym_name"), "omitted routine"
            )


def _check_switch(fn, route, originals, data):
    blocks = fn.regions[0]
    args = [name for name, _ in blocks[0].args]
    given = len(args) - 1
    _expect(route["given"] == given and route["residual"], "fallback contract")
    constants = {}
    for op in blocks[0].ops[:-1]:
        _expect(op.name == "arith.constant", "unexpected entry effect")
        constants[op.res[0]] = op.int_prop("value") % 65536
    switch = blocks[0].ops[-1]
    _expect(
        switch.name == "cf.switch" and switch.args == args[:1],
        "expected a packed-key switch",
    )
    labels = {b.name: b.ops for b in blocks}
    shift, base, immutable = _terms(data)
    actual = {}
    for dest, _, case in switch.edges():
        ops = labels[dest]
        _expect(ops[-1].name == "func.return", "unterminated case")
        if case == 0:
            _expect(
                len(ops) == 1 and constants.get(ops[-1].args[0]) == 0, "zero target"
            )
            actual["0"] = None
            continue
        _expect(
            len(ops) == 2 and ops[0].name == "func.call" and ops[0].res == ops[-1].args,
            "call/return",
        )
        call = ops[0]
        if case is None:
            _expect(
                call.prop("callee") == f"@vm_dispatch_{given}" and call.args == args,
                "fallback",
            )
            continue
        key = case % 65536
        address = base + (key << shift)
        _expect(
            immutable <= address < len(data) and address in originals,
            "unmapped address",
        )
        symbol = originals[address].prop("sym_name")
        _expect(call.prop("callee") == "@" + symbol, "callee")
        actual[str(key)] = symbol
        _check_call(
            [constants.get(x, x) for x in call.args], originals[address], data, args[1:]
        )
    _expect(actual == route["targets"] and "0" in actual, "case inventory")
    _check_complete(actual, originals, data)
    return len(actual)


def check(source, image, text, metadata):
    """Validate the emitted open switches. Finite-domain proofs are a separate obligation."""
    story = story_image(source, image)
    _expect(metadata["sha256"] == story.sha256, "image")
    originals = {
        fn.int_prop("z.address"): fn
        for fn in source.regions[0][0].ops
        if fn.prop("z.address") is not None
    }
    module = ir.parse(text, unregistered=False)
    definitions = {
        fn.prop("sym_name"): fn
        for fn in module.regions[0][0].ops
        if fn.name == "func.func"
    }
    report = metadata["dispatch"]
    sites = report["sites"]
    expected = Counter(
        (fn.prop("sym_name"), op.where, len(op.args) - 1)
        for fn in source.regions[0][0].ops
        for op in fn.walk()
        if op.name == "z.dispatch"
    )
    _expect(
        all(s["domain"] is None for s in sites),
        "finite domains require separate verification",
    )
    routes = report["routes"]
    claims = Counter(
        (s["function"], s["location"], routes[s["route"]]["given"]) for s in sites
    )
    _expect(expected == claims, "source sites")
    uses = Counter(
        (sym, op.where, op.prop("callee")[1:])
        for sym, fn in definitions.items()
        for op in fn.walk()
        if op.name == "func.call" and op.prop("callee")[1:] in routes
    )
    _expect(
        uses == Counter((s["function"], s["location"], s["route"]) for s in sites),
        "route uses",
    )
    return {
        name: _check_switch(
            definitions[name], report["routes"][name], originals, story.data
        )
        for name in sorted(routes)
    }


def main():
    """Check a bundle's dispatch switches against a fresh decode of its story."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("story", type=Path)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--z", type=Path, required=True)
    parser.add_argument("--decoder", default="dezorkify")
    args = parser.parse_args()
    tools = Toolchain.resolve(["mlir-opt"], major=22, plugins=[args.z])
    with tqdm(total=2, unit="stage") as progress:
        source = promote(tools, decode(args.story, args.decoder))
        progress.update()
        result = check(
            source,
            args.story.read_bytes(),
            (args.bundle / "program.mlir").read_text(encoding="utf8"),
            json.loads((args.bundle / "program.json").read_bytes()),
        )
        progress.update()
    print(json.dumps(result))


if __name__ == "__main__":
    main()
