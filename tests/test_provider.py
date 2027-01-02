"""Validate the memory-only DI contract over synthetic story images."""

from hashlib import sha256

import deity_informant_ir as di
from llvm_irbridge import ir
import pytest

from deity_informant_zcode.provider import story_image, story_memory, story_snapshot


def _image(*, version=5, size=128, dynamic=96, pc=80, length=0):
    data = bytearray(size)
    data[0] = version
    data[6:8] = pc.to_bytes(2, "big")
    data[10:14] = bytes.fromhex("0040 0050")
    data[14:16] = dynamic.to_bytes(2, "big")
    data[26:28] = length.to_bytes(2, "big")
    data[40:42] = bytes.fromhex("0003")
    data[-1] = 255
    return bytes(data)


def _module(data, *, source=None, literal=None):
    sha = sha256(data if source is None else source).hexdigest()
    value = literal if literal is not None else f'"0x{data.hex()}"'
    fields = [
        f'z.sha256 = "{sha}"',
        f"z.bytes = dense<{value}> : tensor<{len(data)}xi8>",
        f"z.version = {data[0]} : i32",
        f"z.dynamic_end = {int.from_bytes(data[14:16], 'big')} : i32",
        f"z.static_end = {min(len(data), 65536)} : i32",
    ]
    return ir.Op("builtin.module", [], [], ", ".join(fields), [])


def test_snapshot():
    """A snapshot holds the logical story bytes, entry and immutable span."""
    data = _image(length=32)
    source = data + b"trailing file bytes"
    module = _module(data, source=source)
    assert story_image(module).sha256 is None
    assert story_image(module, source).layout == {
        "version": 5,
        "objects": 64,
        "globals_base": 80,
        "dynamic_end": 96,
        "limit": 128,
    }
    snapshot = story_snapshot(module, source)
    assert di.decode(di.encode(snapshot)) == snapshot
    assert snapshot.scope.entries == (di.Entry(di.Address("story", 80), ()),)
    assert snapshot.scope.image == sha256(source).hexdigest()
    assert snapshot.scope.horizon == di.Finite((0,))
    assert not snapshot.graph.instructions and not snapshot.graph.edges
    assert not snapshot.results and not snapshot.evidence and not snapshot.memory.writes
    (state,) = snapshot.memory.states
    assert state.immutable == (di.Span(di.Address("story", 96), 32),)
    assert state.values[-1] == di.Cell(di.Address("story", 127), 255)
    assert bytes(cell.value for cell in state.values) == data


@pytest.mark.parametrize("version,pc,entry", [(3, 75, 75), (6, 15, 85), (7, 70, 70)])
def test_entry(version, pc, entry):
    """The initial PC follows the version's encoding of the header field."""
    data = _image(version=version, pc=pc, dynamic=128)
    module = _module(data, literal=str([*data[:-1], -1]))
    snapshot = story_snapshot(module, data, label="raw")
    assert snapshot.scope.entries[0].pc.offset == entry
    assert snapshot.memory.states[0] == story_memory(module, data, label="raw")
    assert snapshot.memory.states[0].immutable == ()


def test_high_memory():
    """Stories above 64K keep all bytes while the layout limit stays at 65536."""
    data = _image(version=8, size=65544, length=8193)
    module = _module(data)
    assert story_image(module).layout["limit"] == 65536
    assert story_memory(module, data).values[-1].address.offset == 65543


@pytest.mark.parametrize(
    "data,reason",
    [
        (_image(size=63), "length"),
        (_image(length=33), "length"),
        (_image(dynamic=129), "layout"),
        (_image(version=2), "layout"),
        (_image(pc=128), "initial PC"),
    ],
)
def test_invalid_header(data, reason):
    """Header fields inconsistent with the image are rejected."""
    with pytest.raises(ValueError, match=reason):
        story_snapshot(_module(data), data)


def test_invalid_pairing():
    """A source file not matching the module's bytes or digest is rejected."""
    data = _image()
    other = data[:-1] + bytes([0])
    with pytest.raises(ValueError, match="z.sha256"):
        story_image(_module(data), other)
    with pytest.raises(ValueError, match="z.bytes"):
        story_image(_module(data, source=other), other)
    with pytest.raises(ValueError, match="length"):
        story_image(_module(data, source=data + b"x"), data + b"x")
    with pytest.raises(ValueError, match="label"):
        story_memory(_module(data), data, label="")
    with pytest.raises(ValueError, match="original file"):
        story_memory(_module(data), None)


def test_invalid_attributes():
    """Attributes that contradict or malform the byte vector are rejected."""
    data = _image()
    module = _module(data)
    module.props = module.props.replace("z.version = 5", "z.version = 3")
    with pytest.raises(ValueError, match="z.version"):
        story_image(module)
    with pytest.raises(ValueError, match="dense"):
        story_image(_module(data, literal="0"))
    with pytest.raises(ValueError, match="invalid byte"):
        story_image(_module(data, literal="[256]"))
