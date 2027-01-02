# deity-informant-zcode

Recover standard MLIR from Z-machine versions 3–8 using dezorkify, llvm-irbridge and Deity Informant. Export DI word SSA, structured C, source locations and an optional Deity Informant memory snapshot.

For [fixed-address recovery](docs/backend.md#physical-layout) install `'.[layout]'` and use `python -m deity_informant_zcode.layout_ir story.z5 layout.json`.

MLIR recovery requires Linux, Python 3.12+, LLVM/MLIR 22, `irbridge-read`, `dezorkify` and its matching Z dialect plugin. V3 word SSA also requires the matching dezorkify Python extension with `Program.text`. See [setup and output contracts](docs/backend.md).

```sh
python -m pip install '.[structured]'
deity-informant-zcode story.z5 out/story --z /path/to/z.so --c --snapshot
mlir-opt-22 out/story/program.mlir -o /dev/null
deity-informant-zcode story.z5 out/ssa --z /path/to/z.so --structured-only
```

Use [the survey](docs/backend.md#survey) to verify a directory of story files without running them.
