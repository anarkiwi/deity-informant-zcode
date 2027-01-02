# Z-machine instruction effects

`Z3`, `Z4`, `Z5`, `Z7` and `Z8` subclass `deity_informant_ir.Provider`, and `ZMachine.of(version)`
returns the class of a version. `effects(site, data)` consumes one instruction from consecutive
bytes and preserves the site's mapping and variant. A truncated or undefined instruction or an
out-of-range PC raises `ValueError`. Unsupported instructions raise `NotImplementedError`.

## Boundary

| Component | Owns |
| --- | --- |
| deity-informant-zcode | Z-machine instructions as IR effects, and story layouts |
| [dezorkify](https://github.com/anarkiwi/dezorkify) | the story format, disassembly and the reference virtual machine |
| [deity-informant](https://github.com/anarkiwi/deity-informant) | discovery, analysis, MLIR and the lift |
| [deity-informant-emitc](https://github.com/anarkiwi/deity-informant-emitc) | C |
| [llvm-irbridge](https://github.com/anarkiwi/llvm-irbridge) | every LLVM and MLIR tool call |

The package imports only deity-informant-ir, tqdm and, for layouts and the reference, the
dezorkify Python package. It starts no process. [A test](../tests/test_boundaries.py) enforces
this and the public names: `ZMachine`, the version classes, `assemble`, `encode`, `choices` and
the modules `provider`, `corpus`, `reference`, `layout_ir`, `survey`, `assembly` and `literal`.

## Supported encodings

| Class | Coverage |
| --- | --- |
| Forms | Long, short, variable with one or two type bytes, and extended. Store and branch bytes and inline text belong to the instruction. |
| Arithmetic | add, sub, mul, signed div and mod, and, or, not, log_shift, art_shift |
| Branches | je with one to four operands, jl, jg, jz, test, jump, inc_chk, dec_chk, piracy, check_arg_count, and branches that return |
| Variables | load, store, push, pull, pop, inc, dec, with variable numbers that are operands |
| Memory | loadw, loadb, storew, storeb, copy_table, scan_table |
| Calls | every call form, ret, rtrue, rfalse, ret_popped, catch, throw |
| Objects | attributes, get_parent, get_sibling, get_child, jin, insert_obj, remove_obj, and get_prop, get_prop_addr, get_prop_len, get_next_prop, put_prop |
| Text | print, print_ret, print_addr, print_paddr, print_obj, print_char, print_num, new_line, with abbreviations, ten-bit codes and the alphabet table of a story |
| Streams | output_stream to and from memory tables, nested |
| Host | every other instruction of these versions that the list below does not exclude |

These are not supported:

| Instructions | They need |
| --- | --- |
| sread, aread, tokenise, encode_text | the dictionary lexer |
| print_table | the cursor of the host's screen |
| restart, and a restore or restore_undo that succeeds | a host that replaces memory and registers |
| Version 6 and its instructions | its screen model and a called main routine |

These are assumed of a story and not checked:

* It does not divide by zero, name object 0, ask for a property that an object lacks in
  put_prop, or return from its outermost frame.
* It reads within the story and writes within dynamic memory, so never the private stack.
* A sibling chain contains the object that remove_obj and insert_obj unlink.
* Abbreviations do not nest. Inline text is at most `fetch_bytes` long.

## IR conventions

* Memory `m` holds the story from address zero, with 24 address bits in 32-bit values. Data
  addresses of instructions wrap at 65536. Words are big-endian and accessed by byte.
* The Z-machine keeps frames and evaluation stacks outside its memory. The projection puts
  them in a private region of `m` that the host places above the story and above 65536, where
  no data address of a story reaches. Only `m` can be indexed by a computed address.
* The little-endian register space `r` holds SP, FP, the stack base SB, the stream record
  pointer S3P and the text pointers TP and RP as addresses, then the words S3T, S3N, A0 to A3,
  X and Y and the bytes S3D, PHASE, TK, TS, MD, TH, RK and TA. `provider.NAMES`, `WORDS` and
  `BYTES` list them. The host sets SP, FP, SB and S3P and clears the rest.
* A frame is the return address and the caller's FP as four bytes each, the variable that takes
  the result, whether the result is discarded, the argument count and the local count, then the
  locals and the evaluation stack. SP is the address of the free word above the stack. A call
  writes fifteen locals, those past the routine's count into free stack.
* A call reads the routine header. From version 5 a constant routine is a CALL with `aux` and
  the saved address as its input. Earlier versions place defaults before the code, so every call
  there ends with BRANCHIND, as a computed one does. Returns end with RETURN. catch stores FP
  less SB.
* Constants in `c` keep the addresses of their operand bytes as origins, low byte first.
* An effect that depends on a value selects between addresses. An access that does not apply
  reads or writes the free word at SP.
* Instructions that repeat take one step per iteration and transfer to their own address, as
  Z80 block instructions do. PHASE is nonzero between steps. The first step reads variable
  operands into A0 to A3 and later steps read those. X, Y and the text registers hold the
  place. A step repeats reads that locate its tables.
* Text takes one Z-character per step. Each ZSCII code goes as two bytes, high first, to port
  0, or to port 3 while a memory table is selected, which the step has also written.
* The host keeps the screen's state. Text reaches port 0 whichever window and whether or not
  stream 1 is selected, and the host applies `set_window` and `output_stream` from their ports.
  ZSCII above 154 is not translated to Unicode.
* Every other host instruction has a port: its number for 2OP, and 80h, B0h, E0h or 100h more
  for 1OP, 0OP, VAR and EXT. It writes the operand count, then each operand high byte first,
  and reads a result or branch condition as one word. get_cursor reads two. Port accesses have
  role `port` and an `io` base. random reads its result, which the host draws.
* quit writes its port and transfers to address 0, which holds the header and no code.

## Verification

The [vector tests](../tests/test_vectors.py) run [stories by opcode class](../tests/cases.py)
for each version from IR effects in main Deity Informant's flat program, and compare the PC,
registers, memory, frames and printed text with the dezorkify virtual machine through
[the reference](../deity_informant_zcode/reference.py). The [pipeline tests](../tests/test_pipeline.py)
discover each story, emit MLIR, compile the C and compare its run. They need LLVM 22's
`mlir-opt`, GCC and llvm-irbridge's reader on PATH. Step counts exceed the machine's where an
instruction repeats. The token of catch is compared only through throw.

`python tools/corpus_decode.py DIRECTORY` decodes every instruction that dezorkify
disassembles in a directory of stories and counts unsupported ones by opcode.

`python tools/story_opening.py DIRECTORY` runs each story from IR effects until its first read
of input or host answer, and compares the text with what the dezorkify machine prints before
its first prompt.
