# Z-machine instruction effects

`Z3`, `Z4`, `Z5`, `Z7` and `Z8` subclass `deity_informant_ir.Provider`, and `ZMachine.of(version)`
returns the class of a version. `effects(site, data)` consumes one instruction from consecutive
bytes and preserves the site's mapping and variant. Input that ends before the instruction
raises `deity_informant_ir.provider.Truncated`, and an undefined instruction, a missing operand
or an out-of-range PC raises `ValueError`. Every instruction of these versions has effects.

## Boundary

| Component | Owns |
| --- | --- |
| deity-informant-zcode | Z-machine instructions as IR effects, and story layouts |
| [dezorkify](https://github.com/anarkiwi/dezorkify) | the story format, disassembly and the reference virtual machine |
| [deity-informant](https://github.com/anarkiwi/deity-informant) | discovery, analysis, MLIR and the lift |
| [deity-informant-emitc](https://github.com/anarkiwi/deity-informant-emitc) | C |
| [llvm-irbridge](https://github.com/anarkiwi/llvm-irbridge) | every LLVM and MLIR tool call |

The package imports only deity-informant-ir, tqdm and, for layouts and the reference, the
dezorkify Python package. It starts no process, and its tests import neither the lifter nor a
compiler. [A test](../tests/test_boundaries.py) enforces this and the public names: `ZMachine`,
the version classes, `assemble`, `encode`, `choices` and the modules `provider`, `host`,
`corpus`, `reference`, `layout_ir`, `survey`, `assembly` and `literal`.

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
| Text | print, print_ret, print_addr, print_paddr, print_obj, print_char, print_num, print_table, new_line, with abbreviations, ten-bit codes and the alphabet table of a story |
| Streams | output_stream to and from memory tables, nested, and the transcript bit of Flags 2 |
| Input | sread, aread and read_char, tokenise with any dictionary, encode_text |
| State | save, restore, save_undo, restore_undo, restart and quit, which stop for the host |
| Host | every other instruction of these versions |

Version 6 is not supported. Its windows, pictures, menus and mouse are a second host
protocol, and its story starts with a call of a main routine and not at an address, so it
needs its own frame layout at the entry. Nothing in the contract stands in its way.

These are assumed of a story and not checked:

* It does not divide by zero, read a property of object 0, ask for a property that an object
  lacks in put_prop, or return from its outermost frame. Object 0 has no attributes,
  relatives or name, and instructions that would change it do nothing.
* It reads within the story and writes within dynamic memory, so never the private stack.
* A sibling chain contains the object that remove_obj and insert_obj unlink.
* Abbreviations do not nest.

## IR conventions

* Memory `m` holds the story from address zero, with 24 address bits in 32-bit values. Data
  addresses of instructions wrap at 65536. Words are big-endian and accessed by byte.
* The Z-machine keeps frames and evaluation stacks outside its memory. The projection puts
  them in a private region of `m` that the host places above the story and above 65536, where
  no data address of a story reaches. Only `m` can be indexed by a computed address.
* The little-endian register space `r` holds SP, FP, the stack base SB, the stream record
  pointer S3P, the text pointers TP and RP and the address PC of an instruction that waits,
  then the words, the bytes and the 64-bit accumulator of an encoded word that
  `provider.NAMES`, `WORDS` and `BYTES` list. The host sets SP, FP, SB and S3P and clears the
  rest.
* A frame is the return address and the caller's FP as four bytes each, the variable that takes
  the result, whether the result is discarded, the argument count and the local count, then the
  locals and the evaluation stack. SP is the address of the free word above the stack. A call
  writes fifteen locals, those past the routine's count into free stack.
* A call reads the routine header. From version 5 a constant routine is a CALL with `aux` and
  the saved address as its input. Earlier versions place defaults before the code, so a call
  there is a CALLIND, as a computed one is. Returns end with RETURN. catch stores the number of frames, one more than DEPTH holds, and throw leaves a frame in each step down to it.
* Constants in `c` keep the addresses of their operand bytes as origins, low byte first.
* An effect that depends on a value is guarded by a SKIP, so an access that does not apply
  does not happen.
* An instruction with a loop takes one step per iteration and ends the others with REPEAT, so
  it is counted once. PHASE is nonzero between steps. A step that reads variable operands
  keeps them in A0 to A3 for the later ones. X, Y, N and the text registers hold the place.
* Inline text is data of its instruction: only the opcode is fetched, the text is read through
  the bus, and the instruction leaves by a BRANCHIND to the address after it. Text takes one
  Z-character per step. Each ZSCII code goes as two bytes, high first, to port 0, or to port 3
  while a memory table is selected, which the step has also written. A table takes nothing
  for code 0 and a question mark for a code that prints no character.
* A line is divided in the machine: a character, a separator or a dictionary entry in each
  step. The dictionary is searched from its first entry, so one that is not sorted is read as
  it is.
* The host owns what is outside memory and registers: the screen, the streams other than
  memory tables, random draws, input and saved states. [`host.Host`](../deity_informant_zcode/host.py)
  is one, with scripted lines, keys and draws. Text reaches port 0 whichever window and
  whether or not stream 1 is selected, and the host applies `set_window` and `output_stream`
  from their ports.
* A host instruction has a port: its number for 2OP, and 80h, B0h, E0h or 100h more for 1OP,
  0OP, VAR and EXT. It writes the operand count, then each operand high byte first, and reads
  a result or branch condition as one word. get_cursor reads two. print_table writes the
  number of each row it begins. Port accesses have role `port` and an `io` base.
* An instruction that waits for the host writes its request, puts its own address in PC and
  transfers to address 0, which holds the header and no code. That ends the run. The host
  then gives the state to go on from, by default the same, and starts a run at PC, where the
  instruction reads its answer: a word, or for a line its length, its characters and the key
  that ended it. save_undo reads 1, and 2 when restore_undo has put its state back, restart
  goes on from the first state, and both keep the low bits of Flags 2. quit waits for no
  answer. The instruction counts once for the stop and once for its completion.

## Verification

The [vector tests](../tests/test_vectors.py) run [stories by opcode class](../tests/cases.py)
for each version on the reference interpreter of the contract under the host, and compare
every turn with the dezorkify virtual machine through
[the reference](../deity_informant_zcode/reference.py): the address where it waits, memory,
frames, the text of the lower window and the count of instructions. The
[provider tests](../tests/test_provider.py) run the conformance suite of the contract on every
instruction of those stories. Lifting to C
is tested in main Deity Informant.

`python tools/corpus_decode.py DIRECTORY` decodes every instruction that dezorkify
disassembles in a directory of stories, checks its effects against the contract and counts
failures by opcode.

`python tools/story_opening.py DIRECTORY --script FILE` plays each story with the lines of a
script, and compares every turn in the same way.
