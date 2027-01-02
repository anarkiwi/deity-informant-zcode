"""Verify recovered MLIR and syntax-check structured C without running a story."""

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
from importlib import import_module
from multiprocessing import get_context
from pathlib import Path
from subprocess import CalledProcessError

from llvm_irbridge import Toolchain, execute
from tqdm import tqdm

from .backend import decode, promote, recover, render
from .structured import encode_graph


def inspect(path, tools, plain, decoder, structured_dir=None):
    """Recover one story and return a result row naming the stage reached."""
    row = {"story": path.name, "status": "decode"}
    try:
        source = decode(path, decoder)
        row["status"] = "promote"
        module = promote(tools, source)
        if structured_dir is not None:
            row["status"] = "structured"
            graph, encoded = encode_graph(module, path.read_bytes(), decoder)
            row["status"] = "write"
            (structured_dir / (path.name + ".json")).write_bytes(encoded)
            row.update(
                status="ok",
                version=graph.attrs["version"],
                sha256=graph.attrs["sha256"],
                routines=len(graph.functions),
                bytes=len(encoded),
            )
            return row
        names = ("push", "pop", "getvar", "setvar")
        operations = {"z." + name for name in names}
        row["frame_ops"] = sum(op.name in operations for op in module.walk())
        row["status"] = "recover"
        program = recover(tools, module, path.read_bytes())
        metadata = program.metadata
        dispatch = metadata["dispatch"]
        row.update(
            dispatches=len(dispatch["sites"]),
            residual_sites=sum(
                dispatch["routes"][site["route"]]["residual"]
                for site in dispatch["sites"]
            ),
            frame_calls=sum(
                program.mlir.count("callee = @vm_" + name + "}") for name in names
            ),
            version=metadata["layout"]["version"],
            sha256=metadata["sha256"],
            routines=len(metadata["functions"]) - len(dispatch["routes"]),
            poison=metadata["poison"],
            loads=program.mlir.count('"memref.load"'),
            stores=program.mlir.count('"memref.store"'),
        )
        row["status"] = "verify"
        plain.run("mlir-opt", ["-o", "/dev/null"], program.mlir)
        row["status"] = "emit"
        text, _ = render(tools, program)
        row.update(lines=len(text.splitlines()), status="clang")
        result = execute(
            [
                plain.tools["clang"],
                "-std=c11",
                "-pedantic-errors",
                "-fsyntax-only",
                "-x",
                "c",
                "-",
            ],
            text,
        )
        row.update(status="ok", warnings=result.stderr.count("warning:"))
    except CalledProcessError as error:
        row["error"] = error.stderr or str(error)
    except (ValueError, TypeError, RuntimeError, LookupError, OSError) as error:
        row["error"] = repr(error)
    return row


def main():
    """Survey every story in a directory into a CSV file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--z")
    parser.add_argument("--llvm")
    parser.add_argument("--decoder", default="dezorkify")
    parser.add_argument("--jobs", type=int, default=1)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--layout-dir", type=Path, help="export physical location layouts"
    )
    modes.add_argument(
        "--structured-dir",
        type=Path,
        help="export DI word SSA instead of standard MLIR and C",
    )
    args = parser.parse_args()
    paths = sorted(
        (p for p in args.directory.iterdir() if p.is_file()),
        key=lambda p: -p.stat().st_size,
    )
    if not paths or args.jobs < 1 or args.output.exists():
        parser.error("need input files, a positive job count and a new output file")
    if args.layout_dir is None:
        if not args.z:
            parser.error("--z is required for MLIR recovery")
        tools = Toolchain.resolve(
            ["mlir-opt"], major=22, directory=args.llvm, plugins=[args.z]
        )
    if args.layout_dir is not None:
        args.layout_dir.mkdir(parents=True)
        fields = (
            "story status version sha256 routines bytes issues overlap unexplained"
            " error"
        ).split()
    elif args.structured_dir is not None:
        args.structured_dir.mkdir(parents=True)
        plain = None
        fields = "story status version sha256 routines bytes error".split()
    else:
        plain = Toolchain.resolve(["mlir-opt", "clang"], major=22, directory=args.llvm)
        fields = (
            "story status version sha256 routines poison loads stores frame_ops"
            " frame_calls dispatches residual_sites lines warnings error"
        ).split()
    failed = 0
    with (
        args.output.open("x", encoding="utf8", newline="") as stream,
        ProcessPoolExecutor(args.jobs, mp_context=get_context("spawn")) as pool,
    ):
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        if args.layout_dir is not None:
            layout = import_module(".layout_ir", __package__)
            futures = {
                pool.submit(
                    layout.export, path, args.layout_dir / (path.name + ".json")
                ): path
                for path in paths
            }
        else:
            futures = {
                pool.submit(
                    inspect, path, tools, plain, args.decoder, args.structured_dir
                ): path
                for path in paths
            }
        for future in tqdm(as_completed(futures), total=len(paths), unit="story"):
            if error := future.exception():
                row = {
                    "story": futures[future].name,
                    "status": "worker",
                    "error": repr(error),
                }
            else:
                row = future.result()
            writer.writerow(row)
            failed += row["status"] != "ok"
            stream.flush()
    if failed:
        raise SystemExit(f"{failed} of {len(paths)} stories failed")


if __name__ == "__main__":
    main()
