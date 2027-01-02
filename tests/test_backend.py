"""Synthetic MLIR and compiled array semantics, adapted from invisisolver tests."""

from hashlib import sha256
import json
import sys

from llvm_irbridge import Toolchain, execute, ir
import pytest

from deity_informant_zcode import backend, cli, survey


@pytest.fixture(scope="module", name="tools")
def llvm_tools():
    """Resolve the LLVM tools once for the module."""
    return Toolchain.resolve(["mlir-opt", "clang"], major=22)


def source(body, version=3, *, local_count=0):
    """Return a p-code module around body for a blank story of the given version."""
    data = bytearray(12288)
    data[0] = version
    data[64] = local_count
    data[6:8] = bytes.fromhex("0040")
    data[10:16] = bytes.fromhex("0080 1770 2000")
    return f"""module attributes {{
    z.sha256 = "{sha256(data).hexdigest()}", z.version = {version} : i32,
    z.dynamic_end = 8192 : i32, z.static_end = 12288 : i32,
    z.bytes=dense<"0x{data.hex()}"> : tensor<12288xi8>
    }} {{ {body} }}"""


def function(name, arity, *, symbol=None, attrs="", result="i16"):
    """Return a function wrapping a single z operation of the given arity."""
    args = [f"%a{i}" for i in range(arity)]
    signature = ", ".join(a + ":i16" for a in args)
    types = ", ".join(["i16"] * arity)
    lhs = "%v = " if result else ""
    ret = "return %v : i16" if result else "return %a0 : i16"
    if result == "i1":
        ret = "%wide = arith.extui %v : i1 to i16 return %wide : i16"
    return f"""func.func @test_{symbol or name}({signature}) -> i16 {{
      {lhs}"z.{name}"({", ".join(args)}) {attrs} : ({types}) -> {result or "()"} loc("story":123:1)
      {ret}
    }}"""


def compile_and_run(tools, tmp_path, program, harness):
    """Verify a program, render it to C and run it with a harness."""
    tools.run("mlir-opt", ["-o", "/dev/null"], program.mlir)
    code, locations = backend.render(tools, program)
    assert not any(
        x in code
        for x in ("vm_prop", "vm_insert", "vm_scan", "vm_div", "expand_object_")
    )
    nlines = len(code.splitlines())
    assert all(0 < n <= nlines for n in locations)
    if '"story":123:1' in program.mlir:
        assert any('"story":123:1' in values for values in locations.values())
    path = str(tmp_path / "test")
    execute(
        [
            tools.tools["clang"],
            "-std=c11",
            "-pedantic-errors",
            "-O2",
            "-x",
            "c",
            "-",
            "-o",
            path,
        ],
        code + harness,
    )
    execute([path], "", cwd=str(tmp_path))


@pytest.mark.parametrize("version", [3, 5, 8])
def test_objects(version, tools, tmp_path):
    """Object tree, attribute and property lowering follows each version's layout."""
    functions = [
        function(name, 1) for name in ("parent", "child", "sibling", "proplen")
    ]
    functions += [function(name, 2) for name in ("prop", "propnext", "propaddr")]
    functions += [
        function(name, n, result="")
        for name, n in (("setprop", 3), ("insert", 2), ("remove", 1))
    ]
    functions.append(function("attr", 2, result="i1"))
    for value in ("true", "false"):
        functions.append(
            function(
                "setattr", 2, symbol=value, attrs="{has = " + value + "}", result=""
            )
        )
    program = backend.recover(tools, ir.parse(source("\n".join(functions), version)))
    assert '"memref.load"' in program.mlir and '"memref.store"' in program.mlir
    assert '"z.' not in program.mlir
    assert '"story":123:1' in program.mlir
    compile_and_run(
        tools, tmp_path, program, f"\n#define VM {version}\n#define TOP 12288\n" + TREE
    )


TREE = r"""
#include <assert.h>
#include <setjmp.h>
#include <string.h>

static void put_word(uint16_t at, uint16_t value) {
    ram[at] = value >> 8;
    ram[at+1] = (uint8_t)value;
}


static jmp_buf trap;
static bool expected;

_Noreturn void vm_fault(void) {
    assert(expected);
    longjmp(trap, 1);
}

#define FAULT(expr) do { \
    expected = true; \
    if (setjmp(trap) == 0) { (void)(expr); assert(0); } \
    expected = false; \
} while (0)

#if VM == 3
enum { FIRST=190, STRIDE=9, FLAGS=4, LINK=1, POINTER=197, LARGE=254,
       PAIR=0x20, LONG=0xe9, COUNT=8, DATA=5002 };
#else
enum { FIRST=254, STRIDE=14, FLAGS=6, LINK=2, POINTER=266, LARGE=258,
       PAIR=0x40, LONG=0x89, COUNT=64, DATA=5003 };
#endif

#define test_flag(a,b,c) ((c) ? test_true(a,b) : test_false(a,b))
static void tree(void) {
    uint8_t *m = ram;
    test_insert(2, 1);
    test_insert(LARGE, 1);
    test_insert(3, 1);
    assert(test_child(1) == 3 && test_sibling(3) == LARGE);
    assert(test_parent(LARGE) == 1 && test_sibling(LARGE) == 2);
    assert(m[FIRST+FLAGS+3*LINK-1] == 3);
    assert(m[FIRST+2*STRIDE+FLAGS+2*LINK-1] == (uint8_t)LARGE);
    if (LINK == 2) assert(m[FIRST+2*STRIDE+FLAGS+2] == 1);

    test_insert(LARGE, 4);
    assert(test_child(1) == 3 && test_sibling(3) == 2);
    assert(test_child(4) == LARGE && test_parent(LARGE) == 4);
    assert(!test_sibling(LARGE));
    test_remove(3);
    assert(!test_parent(3) && !test_sibling(3) && test_child(1) == 2);
    test_remove(3);
    test_insert(2, 1);
    assert(!test_sibling(2));
    test_insert(3, 1);
    test_insert(5, 1);
    test_remove(2);
    assert(test_child(1) == 5 && test_sibling(5) == 3 && !test_sibling(3));

    /* A broken sibling chain terminates at zero or trips the cycle bound. */
    test_insert(2, 1);
    m[FIRST+STRIDE+FLAGS+2*LINK-1] = 2;
    FAULT(test_remove(3));
    m[FIRST+STRIDE+FLAGS+2*LINK-1] = 0;
    test_remove(3);
    assert(!test_parent(3) && !test_sibling(3) && test_child(1) == 2);
}

static void flags(void) {
    uint8_t *m = ram;
    m[FIRST] = 1;
    assert(test_attr(1, 7) && !test_attr(1, 0));
    test_flag(1, 0, true);
    test_flag(1, 8, true);
    test_flag(1, FLAGS*8-1, true);
    assert(m[FIRST] == 0x81 && m[FIRST+1] == 0x80 && m[FIRST+FLAGS-1] == 1);
    test_flag(1, 7, false);
    assert(m[FIRST] == 0x80 && test_attr(1, FLAGS*8-1));
    test_flag(1, FLAGS*8, true);
    assert(!test_attr(1, FLAGS*8) && m[FIRST+FLAGS] == 0);
    assert(!test_attr(1, 65535));
    /* The object entry address wraps, while dynamic writes remain bounded. */
    m[VM == 3 ? 183 : 252] = 0x80;
    assert(test_attr(VM == 3 ? 7282 : 4682, 0));
    FAULT(test_flag(VM == 3 ? 891 : 568, 0, true));
}

static void properties(void) {
    uint8_t *m = ram;
    /* A two-word name precedes a byte and an unaligned two-byte value. */
    const uint8_t table[] = {2, 0, 0, 0, 0, 8, 0, PAIR|5, 0xab, 0xcd, 0};
    memcpy(m+4601, table, sizeof table);
    put_word(POINTER, 4601);
    put_word(142, 0x8765);
    put_word(138, 0x1234);
    assert(test_prop(1, 8) == 0 && test_prop(1, 6) == 0x1234);
    assert(test_propaddr(1, 6) == 0 && test_propaddr(1, 8) == 4607);
    assert(test_propaddr(1, 5) == 4609 && test_prop(1, 5) == 0xabcd);
    assert(test_proplen(4607) == 1 && test_proplen(4609) == 2);
    assert(test_propnext(1, 0) == 8 && test_propnext(1, 8) == 5);
    assert(test_propnext(1, 5) == 0);
    test_setprop(1, 8, 0x3456);
    test_setprop(1, 5, 0xffff);
    assert(m[4607] == 0x56 && m[4608] == (PAIR|5));
    assert(m[4609] == 255 && m[4610] == 255 && !m[4611]);
    put_word(138, 0x9988);
    assert(test_prop(1, 6) == 0x9988);
    FAULT(test_prop(1, 65535));
    FAULT(test_setprop(1, 6, 1));
    FAULT(test_propnext(1, 6));

    put_word(POINTER, 5000);
    m[5001] = LONG;
    if (VM != 3) m[5002] = 0x80;
    m[DATA+2] = 0x7f;
    m[DATA+COUNT] = 3;
    m[DATA+COUNT+1] = 0x42;
    assert(test_propnext(1, 0) == 9 && test_propnext(1, 9) == 3);
    assert(test_propaddr(1, 9) == DATA && test_proplen(DATA) == COUNT);
    assert(test_prop(1, 3) == 0x42 && test_prop(1, 8) == 0x8765);
    test_setprop(1, 9, 0xcafe);
    assert(test_prop(1, 9) == 0xcafe && m[DATA+2] == 0x7f);
    m[5001] = 0;
    assert(!test_propnext(1, 0) && !test_propaddr(1, 9));
}

static void boundaries(void) {
    uint8_t *m = ram;
    put_word(POINTER, 8189);
    m[8190] = PAIR|4;
    m[8191] = 0x12;
    m[8192] = 0x34;
    assert(test_prop(1, 4) == 0x1234);
    FAULT(test_setprop(1, 4, 0xabcd));
    assert(m[8191] == 0x12 && m[8192] == 0x34);
    m[8190] = 4;
    test_setprop(1, 4, 0x80);
    assert(m[8191] == 0x80);
    put_word(POINTER, TOP-3);
    m[TOP-2] = PAIR|4;
    assert(test_propaddr(1, 4) == TOP-1);
    FAULT(test_prop(1, 4));
    FAULT(test_propnext(1, 4));
    put_word(POINTER, TOP-1);
    FAULT(test_propaddr(1, 4));
}

int main(void) {

    test_insert(0, 1);
    test_insert(1, 0);
    test_remove(0);
    test_flag(0, 7, true);
    test_setprop(0, 1, 5);
    assert(!test_parent(0) && !test_child(0) && !test_sibling(0));
    assert(!test_attr(0, 7) && !test_prop(0, 1) && !test_propaddr(0, 1));
    assert(!test_propnext(0, 2) && !test_proplen(0));
    static const uint8_t zero[65536] = {0};
    assert(memcmp(ram, zero, sizeof zero) == 0);
    tree();
    flags();
    properties();
    boundaries();
    return 0;
}
"""


def test_words_and_tables(tools, tmp_path):
    """Memory access, division, shifts, scan and copy compute or fault correctly."""
    funcs = [function(k, 2) for k in ("lsh", "ash", "div", "rem", "loadw", "loadb")]
    funcs += [function(k, 3, result="") for k in ("copy", "storeb", "storew")]
    funcs.append(function("scan", 4))
    funcs.append("""func.func @alias(%v:i16) -> i16 {
      "z.set"(%v) {variable=16:i16} : (i16) -> ()
      %r="z.get"() {variable=16:i16} : () -> i16
      return %r : i16
    }""")
    program = backend.recover(tools, ir.parse(source("\n".join(funcs))))
    assert '"arith.divsi"' in program.mlir and '"arith.remsi"' in program.mlir
    compile_and_run(
        tools,
        tmp_path,
        program,
        r"""
#include <assert.h>
#include <setjmp.h>
static jmp_buf trap;
_Noreturn void vm_fault(void) { longjmp(trap,1); }
#define FAULT(expr) do { if (!setjmp(trap)) { (void)(expr); assert(0); } } while(0)
int main(void) {
    assert(alias(0xabcd)==0xabcd && ram[6000]==0xab && ram[6001]==0xcd);
    test_storeb(0x102,6000,1);
    assert(test_loadw(6000,0)==0xab02);
    test_storew(0x3456,65535,1);
    assert(ram[1]==0x34 && test_loadb(65535,3)==0x56);
    ram[8191]=9;
    FAULT(test_storew(1,8191,0));
    assert(ram[8191]==9);
    FAULT(test_loadw(12287,0));
    assert(test_div(32768,65535)==32768 && test_rem(32768,65535)==0);
    assert(test_div(65529,3)==65534 && test_rem(65529,3)==65535);
    assert(test_div(7,65533)==65534 && test_rem(7,65533)==1);
    FAULT(test_div(1,0));
    FAULT(test_rem(1,0));
    assert(test_lsh(0x8001,65535)==0x4000 && test_ash(0x8001,65535)==0xc000);
    assert(test_lsh(1,15)==32768 && test_ash(0x8001,16)==0);
    assert(test_lsh(65535,32768)==0 && test_ash(32768,32768)==65535);
    assert(test_ash(32767,65534)==8191 && test_lsh(12,0)==12);
    ram[30]=1; ram[31]=2; ram[32]=3;
    test_copy(30,31,3);
    assert(test_scan(0x0203,30,2,130)==32 && test_scan(2,30,4,1)==32);
    test_copy(30,31,65533);
    assert(ram[33]==1 && !test_scan(2,30,4,1));
    test_copy(30,0,4);
    assert(!ram[30] && !ram[33] && !test_scan(1,65535,0,128));
    FAULT(test_scan(1,12287,1,128));
    FAULT(test_copy(12288,12,1));
    FAULT(test_copy(12,8192,1));
    return 0;
}
""",
    )


def test_runtime(tools):
    """Host operations lower to named runtime calls and unknown ones are rejected."""
    raw = source("""
    func.func @events(%v:i16) -> i16 {
      "z.print"() {kind=0:i32, at=1234:i32} : () -> ()
      %s="z.sys"() {name="save"} : () -> i16
      %r="z.dispatch"(%s,%v) : (i16,i16) -> i16
      "z.stop"() {kind=0:i32} : () -> ()
    }
    func.func @exit(%v:i16) -> i16 {
      "z.jump"(%v) {address=900:i32} : (i16) -> ()
    }
    func.func @unknown() -> i16 {
      %v = ub.poison : i16
      return %v : i16
    }
    """)
    program = backend.recover(tools, ir.parse(raw))
    assert program.metadata["poison"] == 1
    assert "ub.poison" in program.mlir and "vm_poison" not in program.mlir
    code, _ = backend.render(tools, program)
    assert "vm_print_text(1234" in code and "vm_poison_i16()" in code
    assert set(program.metadata["runtime"]) == {
        "vm_jump",
        "vm_print_text",
        "vm_dispatch_1",
        "vm_sys_save_0_1",
        "vm_quit",
    }
    with pytest.raises(ValueError, match="unsupported"):
        backend.recover(tools, ir.parse(source(function("unknown", 1))))


def test_arguments(tools, tmp_path):
    """A routine reading its argument count receives it as a leading parameter."""
    module = ir.parse(source("""
    func.func @count(%a:i16) -> i16 {
      %v="z.arguments"() : () -> i16 loc("story":123:1)
      return %v : i16
    }
    func.func @caller(%a:i16) -> i16 {
      %x = func.call @count(%a) {z.given=0 : i32} : (i16) -> i16
      %y = func.call @count(%a) : (i16) -> i16
      %r = arith.subi %y, %x : i16
      return %r : i16
    }
    """))
    program = backend.recover(tools, module)
    assert program.metadata["counted"] == ["count"]
    compile_and_run(
        tools,
        tmp_path,
        program,
        "\nint main(void){return caller(7)!=1 || count(4,7)!=4;}\n",
    )


def test_cli(tools, tmp_path, monkeypatch):
    """The command line and export write program files, a snapshot and a survey row."""
    body = "func.func @entry(%x:i16) -> i16 {return %x : i16}"
    pcode = tmp_path / "input.mlir"
    pcode.write_text(source(body), encoding="utf8")
    output = tmp_path / "code"
    monkeypatch.setattr(
        sys,
        "argv",
        ["test", str(pcode), str(output), "--pcode", "--c", "--z", "test.so"],
    )
    monkeypatch.setattr(Toolchain, "resolve", lambda *a, **kw: tools)
    cli.main()
    assert (
        json.loads((output / "program.json").read_text(encoding="utf8"))["layout"][
            "version"
        ]
        == 3
    )
    assert "entry(" in (output / "program.c").read_text(encoding="utf8")
    with pytest.raises(SystemExit):
        cli.main()
    with pytest.raises(ValueError, match="snapshot"):
        cli.export(tools, pcode, output, pcode=True, snapshot=True)
    module = ir.parse(pcode.read_text(encoding="utf8"))
    image = tmp_path / "story"
    image.write_bytes(backend.story_image(module).data)
    decoder = tmp_path / "decode"
    decoder.write_text(
        '#!/bin/sh\ntest "$1" = pcode && cat "' + str(pcode) + '"\n', encoding="utf8"
    )
    decoder.chmod(0o700)
    cli.export(tools, image, tmp_path / "snapshot", decoder=decoder, snapshot=True)
    assert (tmp_path / "snapshot" / "initial.json").exists()
    row = survey.inspect(image, tools, tools, decoder)
    assert row["status"] == "ok" and row["routines"] == 1
    assert survey.inspect(image, tools, tools, "/bin/false")["status"] == "decode"


def test_frame_aliases(tools, tmp_path):
    """Indirect variable numbers alias promoted locals and stack slots."""
    body = """
    func.func @frame(%n:i16, %v:i16, %read:i16) -> i16 attributes {
        z.explicit = "name", z.address = 64 : i32} {
      %one = arith.constant 1 : i16
      %two = arith.constant 2 : i16
      "z.setvar"(%one,%one) : (i16,i16) -> ()
      "z.setvar"(%two,%two) : (i16,i16) -> ()
      "z.push"(%two) : (i16) -> ()
      "z.push"(%one) : (i16) -> ()
      "z.setvar"(%n,%v) : (i16,i16) -> ()
      %a = "z.getvar"(%read) : (i16) -> i16
      %b = "z.pop"() : () -> i16
      %c = "z.pop"() : () -> i16
      %d = arith.addi %a,%b : i16
      %e = arith.addi %d,%c : i16
      return %e : i16
    }
    func.func @empty(%n:i16) -> i16 attributes {z.explicit = "name", z.address = 64 : i32} {
      %one = arith.constant 1 : i16
      %two = arith.constant 2 : i16
      "z.setvar"(%one,%one) : (i16,i16) -> ()
      "z.setvar"(%two,%two) : (i16,i16) -> ()
      %x = "z.getvar"(%n) : (i16) -> i16
      return %x : i16
    }
    func.func @merge(%flag:i1, %a:i16, %b:i16) -> i16 attributes {z.explicit = "depth"} {
      cf.cond_br %flag, ^yes, ^no
    ^yes:
      "z.push"(%a) : (i16) -> ()
      cf.br ^done
    ^no:
      "z.push"(%b) : (i16) -> ()
      cf.br ^done
    ^done:
      %v = "z.pop"() : () -> i16
      return %v : i16
    }
    """
    program = backend.recover(tools, ir.parse(source(body, local_count=2)))
    assert program.metadata["runtime"] == ["vm_fault"]
    assert not program.metadata["poison"]
    assert "memref.alloca" not in program.mlir
    compile_and_run(
        tools,
        tmp_path,
        program,
        r"""
#include <assert.h>
#include <setjmp.h>
static jmp_buf trap;
_Noreturn void vm_fault(void) { longjmp(trap, 1); }
int main(void) {
    assert(frame(0,7,0)==16);
    assert(frame(256,7,2)==11);
    assert(frame(257,9,1)==12);
    assert(frame(2,8,1)==4);
    assert(frame(2,8,2)==11);
    assert(frame(16,0x1234,272)==0x1237);
    assert(ram[6000]==0x12 && ram[6001]==0x34);
    assert(empty(2)==2 && empty(16)==0x1234);
    if (!setjmp(trap)) { empty(0); assert(0); }
    assert(merge(1,7,8)==7 && merge(0,7,8)==8);
    if (!setjmp(trap)) { frame(3,9,2); assert(0); }
    if (!setjmp(trap)) { frame(1,9,15); assert(0); }
    return 0;
}
""",
    )


@pytest.mark.parametrize(
    "body",
    [
        '%x = "z.pop"() : () -> i16 return %x : i16',
        """cf.cond_br %flag, ^push, ^done
    ^push:
      "z.push"(%v) : (i16) -> ()
      cf.br ^done
    ^done:
      return %v : i16""",
        '%x = "z.getvar"(%v) : (i16) -> i16 return %x : i16',
    ],
)
def test_unproven_frame(tools, body):
    """A frame without provable heights or locals keeps runtime stack calls."""
    raw = source(
        'func.func @fallback(%flag:i1,%v:i16) -> i16 attributes {z.explicit = "name"} {'
        + body
        + "}"
    )
    program = backend.recover(tools, ir.parse(raw))
    assert any(
        name in program.metadata["runtime"]
        for name in ("vm_getvar", "vm_push", "vm_pop")
    )


def test_bounded_address(tools, tmp_path):
    """An address loaded from a byte needs no second bounds check."""
    raw = source("""
    func.func @bounded(%p:i16) -> i16 {
      %zero = arith.constant 0 : i16
      %a = "z.loadb"(%p,%zero) : (i16,i16) -> i16
      %b = "z.loadb"(%a,%zero) : (i16,i16) -> i16
      return %b : i16
    }
    """)
    program = backend.recover(tools, ir.parse(raw))
    module = ir.parse(program.mlir, unregistered=False)
    checks = [op for op in module.walk() if op.name == "arith.cmpi"]
    assert len(checks) == 1
    compile_and_run(
        tools,
        tmp_path,
        program,
        r"""
#include <assert.h>
#include <setjmp.h>
static jmp_buf trap;
_Noreturn void vm_fault(void) { longjmp(trap, 1); }
int main(void) {
    ram[12287]=255; ram[255]=42;
    assert(bounded(12287)==42);
    if (!setjmp(trap)) { bounded(12288); assert(0); }
    return 0;
}
""",
    )


def test_deep_guards(tools, tmp_path):
    """Guard nesting past the C block limit is rendered with gotos."""
    stores = "\n".join(
        f"%i{i} = arith.constant {i} : i16\n"
        f'"z.storew"(%i{i}, %p, %i{i}) : (i16, i16, i16) -> ()'
        for i in range(128)
    )
    raw = source(f"func.func @fill(%p:i16) -> i16 {{ {stores} return %p : i16 }}")
    program = backend.recover(tools, ir.parse(raw))
    text, _ = backend.render(tools, program)
    assert "goto " in text
    compile_and_run(
        tools,
        tmp_path,
        program,
        r"""
#include <assert.h>
#include <stdlib.h>
_Noreturn void vm_fault(void) { abort(); }
int main(void) {
    assert(fill(2)==2);
    for(unsigned i=0;i<128;i++) assert(ram[2+2*i]==0 && ram[3+2*i]==i);
    return 0;
}
""",
    )
