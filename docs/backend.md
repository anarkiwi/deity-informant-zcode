# Z-code backend

## Installation

Use Python 3.12 or newer on Linux. The backend uses llvm-irbridge 0.3, deity-informant-emitc 0.3 and deity-informant-ir 0.1. Install `'.[structured]'` for DI word SSA export with IR 0.1.2 or later in the 0.1 series. The native tools must share an LLVM 22 installation. Install the development headers, MLIR tools, Clang and a C++ compiler. Use a matching executable and plugin from [dezorkify](https://github.com/anarkiwi/dezorkify). The decoder supplies instruction boundaries, default arguments and frame conventions.

From the backend checkout, install the Python dependencies and build the native reader.

```sh
python -m pip install .
export LLVM=/usr/lib/llvm-22
export PATH="$LLVM/bin:$PATH"
mkdir -p build
LLVM_CONFIG="$LLVM/bin/llvm-config" sh "$(python -c 'from llvm_irbridge.reader import BUILD; print(BUILD)')" build/irbridge-read
export PATH="$PWD/build:$PATH"
```

Build the Z plugin from the decoder checkout with `mlir/build.sh out/dialect`. Set `Z_PLUGIN` to the absolute path of its `out/dialect/z.so` and put the corresponding `dezorkify` on PATH. Use `--decoder` to select another executable or `--llvm` for the LLVM bin directory.

The `structured` extra requires dezorkify 0.3.1 or newer for `Program.text`.

## Physical layout

The `layout` extra requires DI IR 0.1.2 and dezorkify 0.3. The layout provider uses the decoder's Python API directly. No MLIR toolchain or story execution is needed for this path.

```sh
python -m pip install '.[layout]'
python -m deity_informant_zcode.layout_ir story.z5 layout.json
python -m deity_informant_zcode.survey stories layout.csv --layout-dir layouts --jobs 4
```

`deity_informant_zcode.layout_ir.convert(image)` takes story bytes. Read the resulting file with `deity_informant_ir.layout.decode`. Each function retains its discovery basis, address, defaults and blocks. The initial code can lack a routine header. Operands name zero-based local or global locations, the evaluation stack, or unsigned constants. A variable number passed by reference remains an operand of a variable access operation. Instructions retain their sizes, encoding forms, operand widths, branch senses and destinations, inline text and direct callees. For inline strings the `phrases` attribute lists the count of ordinary characters since the preceding substitution followed by `a` and an abbreviation index or `z` and an escaped character code. An empty string means no substitutions. Widths count bits.

When the sweep misses the target of a direct call from a named routine, the provider checks for a possible routine header in unexplained or inferred text spans. It follows these references through the decoder without a sweep and marks new functions `referenced`. A direct target can displace a stranded candidate. Any uncovered bytes from the old interpretation become `displaced_candidate` issues. Overlaps with stronger code, invalid direct targets and partially covered named candidates remain `competing_code` issues.

Object properties supply further evidence for indirect calls. A property can point to a zero-terminated table of length-prefixed words. If the table includes a known routine and every value is a possible packed routine address, the provider follows those references. For single-word properties the provider also checks the decoded control flow, local references, byte ownership and transitive calls. Only closed, disjoint candidates become `property` routines. This basis describes a static interpretation, without proving that the story ever calls it. The decoder's original conflict records remain available alongside the revised unexplained intervals.

The initial data segments exclude the union of instruction and header extents, including candidate routines. The provider records unresolved control flow, decode errors, conflicts, overlaps, stranded regions and unexplained bytes as issues. A successful validation checks the byte partition against the supplied disassembly. Discovery of additional code can change that partition. Pin a decoder version for comparable surveys.

## Recovery

```sh
deity-informant-zcode story.z5 out/game --z "$Z_PLUGIN" --c --snapshot
mlir-opt out/game/program.mlir -o /dev/null
clang -std=c11 -pedantic-errors -fsyntax-only out/game/program.c
```

Use a new or empty output directory. For existing p-code use `--pcode` with the output of `dezorkify pcode STORY`. That mode validates the embedded layout and cannot authenticate the original file or produce a verified snapshot.

| Output | Contract |
| --- | --- |
| structured.json | DI word SSA with a typed control-flow graph, literal strings, globals and an initial memory region. |
| program.mlir | Standard MLIR after promotion, lowering, canonicalization and common subexpression elimination. The Z plugin is unnecessary to read this file. |
| program.json | Header layout, entry symbol when known, verified file hash when available, routine addresses and decoder classifications, pre-lowering poison locations, runtime declarations and remaining poison count. |
| initial.json | Optional DI memory snapshot. Its scope is the file image before interpreter startup, with a zero-call horizon. It has no instruction graph or execution evidence. |
| program.c | Optional DI EmitC translation unit for inspection. It defines one 64 KiB RAM window and declares host callbacks. |
| locations.json | Optional map from one-based C lines to MLIR locations. Story locations carry the instruction byte address and operand position. Other locations can describe the decoder's input text or compiler-generated operations. Optimizations may combine or discard locations. |

The binary image remains separate from the standard MLIR and its sidecar. To initialize RAM, copy the first `layout.limit` logical bytes. The snapshot also includes high memory above the data window. Packed text and code references can point there. The original file hash covers padding. The snapshot omits file padding.

## DI word SSA

```sh
deity-informant-zcode story.z5 out/ssa --z "$Z_PLUGIN" --structured-only
```

V3 stories with a dictionary include a deterministic JSON object in `json.loads(program.attrs["zcode_data"])`. The `map`, `objects`, `dictionary` and `abbreviations` fields follow dezorkify's `info --json` schema. Optional `errors` records preserve decoder findings. Property `defaults` start at property one. The `separators` array retains the dictionary separator bytes in source order. Each record in `strings` has a byte address, encoded length and decoded text. This includes adjacent strings in every audited text region, independent of direct references. Inline text is on print operations. The `routines` array maps symbols with a source routine header to its byte address. The `tables` array identifies spans by address, length and decoder kind (`table`, `data` or `unexplained`). Read their bytes from the initial data region. A span may contain multiple tables and does not imply an element type.

Use `--structured-only` for standalone recovery or `--structured` to add this file to the standard bundle. A separate process can read the file with only the generic IR package.

```python
from pathlib import Path
from deity_informant_ir.structured import decode

program = decode(Path("out/ssa/structured.json").read_bytes())
print(program.entry, len(program.functions))
```

This path consumes promoted SSA before runtime and object lowering. The decoder's `disasm --json` provides inline text when needed, including in p-code mode. Definitions, branch arguments, indirect calls and property operations survive explicitly. Program attributes contain the target version, header layout and packed address scale and offsets. The `version` field on the program itself identifies the interchange format. Story PCs accompany operations when available.

* A conditional branch has a Boolean input followed by true and false edges. Edge arguments bind simultaneously to target parameters.
* Constants use unsigned word representation. Result types are comma-separated in the `type` attribute. Signed comparisons and division interpret the high bit as the sign. Arithmetic wraps at the result width.
* Direct calls reference functions by name. The `given` attribute records the actual argument count independently of the padded operands. Indirect calls take a packed word first.
* Global indices start at zero and alias big-endian words at `globals_base`. Dynamic variable numbers on `local_read` and `local_write` retain the machine encoding, including zero for stack top and 16 or greater for globals.
* An indexed store takes value, base and index in that order. A property store takes object, selector and value. The initial memory region starts at zero and covers logical story bytes including high memory. Treat the JSON as private story material.

The graph validates SSA and control flow. A host operation, dynamic call target or poison value remains explicit and requires semantics from the consumer.

## Library

```python
from pathlib import Path
from llvm_irbridge import Toolchain
from deity_informant_zcode.backend import decode, promote, recover, render
from deity_informant_zcode.provider import story_snapshot
from deity_informant_zcode.structured import convert

tools = Toolchain.resolve(["mlir-opt"], major=22, plugins=["/path/to/z.so"])
path = Path("story.z5")
image = path.read_bytes()
module = promote(tools, decode(path))
snapshot = story_snapshot(module, image)
structured = convert(module, image)
program = recover(tools, module, image)
source, locations = render(tools, program)
```

`recover` consumes the promoted module. Read its Z attributes or construct the snapshot before recovery. Consumers can use `program.mlir` directly and skip C emission.

## Semantics and limits

If structured emission exceeds the C11 minimum supported block nesting depth, the C view uses explicit labels for the translation unit. Source locations follow the selected output.

Global, table, object and property accesses alias the same byte array. Word accesses use big-endian order and guard both bytes before a store. Object offsets follow the version's header layout. Runtime property walks reread the pointer, name length and record headers. The generated control flow handles zero objects, missing properties, malformed sibling cycles, overlapping copies and signed division overflow. Bounds failures call `vm_fault`.

The recovered IR retains `ub.poison`. The C presentation uses unresolved typed `vm_poison_*` declarations to avoid silently substituting zero. These are diagnostic markers. Executing such a path would require resolving the undefined value first. The two signed arithmetic helpers in C legalize widened signed division and remainder for EmitC. The corresponding operations in MLIR use ordinary integer arithmetic.

The frame pass propagates stack height over control-flow edges from routine entry. Equal heights at every join allow stack slots to become SSA values. Indirect variable numbers use the low byte. Zero accesses the current stack top without popping. Locals use the routine header count and globals alias RAM. MLIR promotes scalar slots and uses integer ranges to simplify bounds checks. Inconsistent heights, underflow, unreachable blocks or missing local layout evidence leave explicit frame calls in the host interface. The survey records source operations in `frame_ops` and remaining calls in `frame_calls`.

The host must implement text and device I/O, input, random values, indirect calls, any residual frame and stack access, and nonlocal transfers. A routine listed in `counted` takes the actual argument count first. The host must honor this ABI when dispatching. Fault, quit, restart, throw and computed jump callbacks must not return. The trailing return values in these blocks satisfy the function signature. The C is not a complete interpreter.

Decoder candidates remain explicitly marked in the metadata. Successful verification and compilation do not prove their reachability, resolve aliases across unknown host calls or establish behavioral equivalence.

## Survey

```sh
python -m deity_informant_zcode.survey stories out/survey.csv --jobs 4 --z "$Z_PLUGIN"
python -m deity_informant_zcode.survey stories out/structured.csv --jobs 4 --z "$Z_PLUGIN" --structured-dir out/ssa-corpus
```

Supply a directory containing only story images and an unused report path. Each image is checked against the decoder's digest and embedded bytes. The survey verifies the recovered module with plugin-free MLIR and checks the C with Clang. The CSV records failures by stage and counts static operations and warnings. It never runs the stories.

The `--structured-dir` mode requires a new destination directory. It serializes and validates each story as DI word SSA and records the file size, routine count and image digest in the CSV. This mode skips standard lowering and C compilation.

## Tests

```sh
docker build -t zcode-test .
docker run --rm --network none zcode-test
```

The test image builds the native reader and installs the wheel. Synthetic fixtures exercise generic MLIR and compile and run generated C using controlled inputs. Full story integration requires the decoder and Z plugin described above.

## Packed calls

Recovery follows each dispatch key backward through SSA joins, selects, adjacent
stack transfers and word loads. Reads in the immutable region use the embedded
image. For dynamic words, every predecessor must supply a whole-word store.
A partial overlap, unknown destination, external effect or live-in word blocks
that proof. The analysis requires the host to preserve the story's static bytes.

The `dispatch` section in program.json lists each source site and its packed
key domain. A null domain means unknown. Routes share switches by arity and
key set. Each case tests an actual packed address, including the special zero
return. A recognized immutable routine uses its declared parameter count,
initial locals and actual argument count. Other keys retain a runtime fallback.
A case identifies a translation for that key, without asserting reachability.
Candidate routines keep their decoder classification. Generated routines have
basis `dispatch` and are excluded from the survey's original routine count.
The survey counts `residual_sites` at the source, before sharing switches.

To check an all-open bundle against the original file and decoder, run

```sh
python -m deity_informant_zcode.check_dispatch story.z5 out/game --z "$Z_PLUGIN"
```

The checker verifies site locations and arities, case coverage, argument and
default wiring, zero returns and fallback calls. It fails closed on finite
domain claims or transforms that obscure the expected switch shape. It cannot
certify the decoded function bodies or prove which cases are reachable.

### Whole-program audit

```sh
python -m deity_informant_zcode.audit story.z5 out/dispatch-audit.json --z "$Z_PLUGIN"
```

This runs the decoder's fixed-point analysis twice with closure checking.
The strict analysis disables optional assumptions. The conditional analysis
requests dependencies on the decoder's default assumptions. Each site is
identified by routine address, instruction address and operation ordinal.
A null target set is unknown. An empty list is a known empty set of callees.
The memory section records inferred ends and separation obligations across
the module. It does not establish that every reported operation can affect
each call. Neither report supplies constraints to recovery.
