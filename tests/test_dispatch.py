"""Dispatch proof boundaries, including mutations of memory and routine headers."""

from hashlib import sha256

from llvm_irbridge import Toolchain, ir
import pytest
from test_backend import compile_and_run, source

from deity_informant_zcode import backend, check_dispatch


@pytest.fixture(scope="module", name="tools")
def toolchain():
    """Resolve the LLVM tools once for the module."""
    return Toolchain.resolve(["mlir-opt", "clang"], major=22)


def fixture_text(body, *, version=3, address=8192, count=2):
    """Return p-code and image where @invoke dispatches on a key computed by body."""
    text = source(
        f"""
    func.func @target(%x:i16,%y:i16) -> i16 attributes {{z.address = {address} : i32}} {{
       %n = "z.arguments"() : () -> i16
       %s = arith.addi %x,%y : i16
       %t = arith.addi %s,%n : i16
       return %t : i16
    }}
    func.func @invoke(%arg:i16) -> i16 {{
       %p = arith.constant 4096 : i16
       %z = arith.constant 0 : i16
       %ram = arith.constant 512 : i16
       {body}
       %r = "z.dispatch"(%key,%arg) : (i16,i16) -> i16
       return %r : i16
    }}
    """,
        version,
    )
    start = text.index("0x") + 2
    image = bytearray.fromhex(text[start : text.index('"', start)])
    image[address : address + 5] = bytes([count, 0, 7, 0, 11])
    image[9000:9002] = bytes([16, 0])
    image[40:42] = bytes([0, 1])
    text = text[:start] + image.hex() + text[start + 2 * len(image) :]
    digest = text.index('z.sha256 = "') + len('z.sha256 = "')
    return text[:digest] + sha256(image).hexdigest() + text[digest + 64 :], bytes(image)


def sample(tools, body, **kwargs):
    """Recover the dispatch fixture built around body."""
    text, image = fixture_text(body, **kwargs)
    return backend.recover(tools, ir.parse(text), image)


def test_unknown(tools, tmp_path):
    """An unconstrained key keeps a fallback beside the known targets."""
    program = sample(tools, "%key = arith.addi %arg,%z : i16")
    proof = program.metadata["dispatch"]
    assert proof["sites"][0]["domain"] is None
    assert proof["routes"]["packed_call_0"]["residual"]
    compile_and_run(
        tools,
        tmp_path,
        program,
        r"""
#include <assert.h>
uint16_t vm_dispatch_1(uint16_t key,uint16_t a) { assert(key==a);return 99; }
int main(void) {
    assert(invoke(4096)==4108);
    assert(invoke(0)==0);
    assert(invoke(4097)==99);
    return 0;
}
""",
    )


@pytest.mark.parametrize(
    "version,key", [(3, 4096), (4, 2048), (5, 2048), (6, 2046), (7, 2046), (8, 1024)]
)
def test_versions(tools, version, key):
    """A constant key resolves to its routine under each version's packing."""
    p = sample(tools, f"%key = arith.constant {key} : i16", version=version)
    dispatch = p.metadata["dispatch"]
    assert dispatch["routes"]["packed_call_0"]["targets"] == {str(key): "target"}
    assert not p.metadata["runtime"]
    assert "callee = @target" in p.mlir
    assert ("11 : i16" in p.mlir) == (version < 5)


@pytest.mark.parametrize(
    "address,count,reason",
    [
        (64, 2, "mutable"),
        (8193, 2, "packable"),
        (8192, 16, "invalid"),
        (8192, 3, "signature"),
    ],
)
def test_unusable(tools, address, count, reason):
    """A routine with an unusable header is rejected and left to the fallback."""
    p = sample(tools, "%key = arith.constant 4096 : i16", address=address, count=count)
    assert reason in p.metadata["dispatch"]["rejected"]["target"]
    assert "vm_dispatch_1" in p.metadata["runtime"]


@pytest.mark.parametrize(
    "mutation,closed",
    [
        ("", True),
        ('"z.storeb"(%z,%ram,%z) : (i16,i16,i16) -> ()', False),
        ('"z.storeb"(%z,%ram,%arg) : (i16,i16,i16) -> ()', False),
        ('"z.storeb"(%z,%ram,%p) : (i16,i16,i16) -> ()', True),
        ('%x = "z.random"(%arg) : (i16) -> i16', False),
    ],
)
def test_writer(tools, mutation, closed):
    """A stored word closes the domain unless a later write or call may change it."""
    p = sample(
        tools,
        f"""
       "z.storew"(%p,%ram,%z) : (i16,i16,i16) -> ()
       {mutation}
       %key = "z.loadw"(%ram,%z) : (i16,i16) -> i16
    """,
    )
    site = p.metadata["dispatch"]["sites"][0]
    assert site["domain"] == ([4096] if closed else None)
    assert ("vm_dispatch_1" in p.metadata["runtime"]) != closed


def test_join(tools):
    """Selects and block arguments union their alternatives and immutable words."""
    p = sample(
        tools,
        """
       %at = arith.constant 9000 : i16
       %word = "z.loadw"(%at,%z) : (i16,i16) -> i16
       %flag = arith.cmpi eq,%arg,%z : i16
       %s = arith.select %flag,%word,%z : i16
       cf.cond_br %flag,^join(%s:i16),^other
    ^other:
       cf.br ^join(%p:i16)
    ^join(%key:i16):
    """,
    )
    site = p.metadata["dispatch"]["sites"][0]
    assert site["domain"] == [0, 4096]
    assert site["evidence"] == [{"immutable": 9000, "word": 4096}]
    assert "vm_dispatch_1" not in p.metadata["runtime"]


@pytest.mark.parametrize(
    "other,expected",
    [('"z.storew"(%z,%ram,%z) : (i16,i16,i16) -> ()', [0, 4096]), ("", None)],
)
def test_all_paths(tools, other, expected):
    """A load is closed only when every incoming path writes the word."""
    p = sample(
        tools,
        f"""
       %flag = arith.cmpi eq,%arg,%z : i16
       cf.cond_br %flag,^left,^right
    ^left:
       "z.storew"(%p,%ram,%z) : (i16,i16,i16) -> ()
       cf.br ^join
    ^right:
       {other}
       cf.br ^join
    ^join:
       %n = "z.loadw"(%ram,%z) : (i16,i16) -> i16
       "z.push"(%n) : (i16) -> ()
       %key = "z.pop"() : () -> i16
    """,
    )
    assert p.metadata["dispatch"]["sites"][0]["domain"] == expected


def test_live_in_stack(tools):
    """A pop without a push in its block leaves the domain open."""
    p = sample(tools, '%key = "z.pop"() : () -> i16')
    assert p.metadata["dispatch"]["sites"][0]["domain"] is None


def test_cycle(tools):
    """A block argument fed by its own loop edge still resolves."""
    p = sample(
        tools,
        """
      cf.br ^loop(%p:i16)
    ^loop(%key:i16):
      %flag = arith.cmpi eq,%arg,%z : i16
      cf.cond_br %flag,^loop(%key:i16),^exit
    ^exit:
    """,
    )
    assert p.metadata["dispatch"]["sites"][0]["domain"] == [4096]


def test_check_mutations(tools):
    """The checker accepts the emitted switch and rejects altered code or metadata."""
    text, image = fixture_text("%key = arith.addi %arg,%z : i16")
    program = backend.recover(tools, ir.parse(text), image)

    def validate(mlir):
        return check_dispatch.check(ir.parse(text), image, mlir, program.metadata)

    assert validate(program.mlir) == {"packed_call_0": 2}
    for old, new in [("11 : i16", "12 : i16"), ("4096]", "4097]")]:
        with pytest.raises(ValueError, match="dispatch mismatch"):
            validate(program.mlir.replace(old, new))
    program.metadata["dispatch"]["sites"][0]["location"] = "altered"
    with pytest.raises(ValueError, match="source sites"):
        validate(program.mlir)
