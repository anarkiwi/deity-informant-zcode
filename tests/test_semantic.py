"""V3 object, dictionary and string records."""

import json
from types import SimpleNamespace

import pytest

from deity_informant_zcode import semantic


def test_initial_data(monkeypatch):
    """Semantic data lists objects, words, tables, routines, defaults and strings."""
    image = bytearray(256)
    image[64:66] = b"\x01\x02"
    image[150:153] = bytes([2, 44, 46])
    objects = [
        {
            "id": 1,
            "attributes": [2],
            "properties": [{"id": 4, "address": 154, "data": [8]}],
        }
    ]
    info = {
        "objects": objects,
        "dictionary": [{"address": 160, "text": "a", "data": [1]}],
        "abbreviations": ["ab"],
        "map": {"objects": 64, "dictionary": 150},
    }
    table = {"address": 64, "length": 62, "kind": "table"}
    spans = [
        table,
        {"address": 200, "length": 2, "kind": "routine"},
        {"address": 202, "length": 6, "kind": "text"},
    ]
    texts = {202: ("abc", 204), 204: ("xyz", 208)}
    program = SimpleNamespace(
        info=lambda: info, audit=lambda: {"spans": spans}, text=texts.__getitem__
    )

    def decode(data, compiled):
        assert data == image and not compiled
        return program

    decode.text = program.text
    monkeypatch.setattr(
        semantic, "import_module", lambda _: SimpleNamespace(Program=decode)
    )
    functions = [SimpleNamespace(address=200, name="code")]
    result = json.loads(semantic.semantic_data(image, functions))
    assert result["objects"] == objects
    assert result["dictionary"] == info["dictionary"]
    assert result["separators"] == [44, 46]
    assert result["tables"] == [table]
    assert result["routines"] == [{"address": 200, "name": "code"}]
    assert result["defaults"] == [258] + [0] * 30
    assert result["strings"] == [
        {"address": 202, "length": 2, "text": "abc"},
        {"address": 204, "length": 4, "text": "xyz"},
    ]
    texts[204] = ("xyz", 210)
    with pytest.raises(ValueError, match="text at 204"):
        semantic.semantic_data(image, functions)


def test_missing_decoder(monkeypatch):
    """A decoder without text support is reported as a runtime error."""
    monkeypatch.setattr(
        semantic, "import_module", lambda _: SimpleNamespace(Program=object)
    )
    with pytest.raises(RuntimeError, match="Program.text"):
        semantic.semantic_data(bytes(256), ())
