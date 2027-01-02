"""Recover DI word SSA, standard MLIR and structured C from Z-code."""

import argparse
import json
from pathlib import Path

import deity_informant_ir as di
from llvm_irbridge import Toolchain
from tqdm import tqdm

from .structured import encode_graph
from .backend import decode, promote, recover, render
from .provider import story_snapshot


def export(
    tools,
    source,
    output,
    *,
    decoder="dezorkify",
    pcode=False,
    c=False,
    snapshot=False,
    structured=False,
    structured_only=False,
):
    """Write the requested recovery artifacts for a story or p-code file to output."""
    if structured_only and (c or snapshot):
        raise ValueError("structured-only cannot include C or a snapshot")
    if snapshot and pcode:
        raise ValueError("a snapshot requires the original story")
    image = None if pcode else source.read_bytes()
    raw = source.read_text(encoding="utf8") if pcode else decode(source, decoder)
    module = promote(tools, raw)
    if snapshot:
        data = di.encode(story_snapshot(module, image))
    if structured or structured_only:
        _, wire = encode_graph(module, image, decoder)
        output.mkdir(parents=True, exist_ok=True)
        (output / "structured.json").write_bytes(wire)
        if structured_only:
            return
    program = recover(tools, module, image)
    output.mkdir(parents=True, exist_ok=True)
    (output / "program.mlir").write_text(program.mlir, encoding="utf8")
    (output / "program.json").write_text(
        json.dumps(program.metadata, indent=2) + "\n", encoding="utf8"
    )
    if snapshot:
        (output / "initial.json").write_bytes(data)
    if c:
        text, locations = render(tools, program)
        (output / "program.c").write_text(text, encoding="utf8")
        (output / "locations.json").write_text(
            json.dumps(locations) + "\n", encoding="utf8"
        )


def main():
    """Parse the command line and export one story."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--llvm", type=Path)
    parser.add_argument(
        "--z", type=Path, required=True, help="dezorkify MLIR dialect plugin"
    )
    parser.add_argument("--decoder", default="dezorkify")
    parser.add_argument(
        "--pcode", action="store_true", help="read dezorkify p-code directly"
    )
    parser.add_argument("--snapshot", action="store_true")
    formats = parser.add_mutually_exclusive_group()
    formats.add_argument(
        "--structured", action="store_true", help="also export DI word SSA"
    )
    formats.add_argument(
        "--structured-only",
        action="store_true",
        help="export DI word SSA without standard MLIR",
    )
    parser.add_argument("--c", action="store_true")
    args = parser.parse_args()
    if args.structured_only and (args.c or args.snapshot):
        parser.error("--structured-only cannot include --c or --snapshot")
    if args.output.exists() and (
        not args.output.is_dir() or any(args.output.iterdir())
    ):
        parser.error("use a new or empty output directory")
    tools = Toolchain.resolve(
        ["mlir-opt"], major=22, directory=args.llvm, plugins=[args.z]
    )
    with tqdm(total=1, unit="story", desc=args.source.name) as progress:
        export(
            tools,
            args.source,
            args.output,
            decoder=args.decoder,
            pcode=args.pcode,
            c=args.c,
            structured=args.structured,
            structured_only=args.structured_only,
            snapshot=args.snapshot,
        )
        progress.update()


if __name__ == "__main__":
    main()
