"""Recover independently grounded call targets without shrinking prior code."""

from types import SimpleNamespace

from deity_informant_ir.layout import Data

from deity_informant_zcode._recovery import callbacks, recover, remaining


def _fn(address, end, basis="candidate"):
    entry = address + 1
    return {
        "entry": entry,
        "address": address,
        "basis": basis,
        "code": [{"pc": entry, "next": end}],
    }


def _listing(*routines):
    return {"routines": list(routines), "unresolved": [], "errors": []}


def _conflict(address, ground="named"):
    return {"address": address, "ground": ground, "conflict": "call"}


def test_follow_named_calls():
    """Grounded call targets replace covered candidates; conflicts raise issues."""
    image = bytes(160) + b"\x10" + bytes(39)
    audit = {
        "length": len(image),
        "conflicts": [
            _conflict(16),
            _conflict(80),
            _conflict(100),
            _conflict(120),
            _conflict(130),
            _conflict(140, "stranded"),
            _conflict(160),
            _conflict(204),
        ],
        "spans": [
            {"address": 0, "kind": "table"},
            {"address": 64, "kind": "unexplained"},
            {"address": 128, "kind": "text"},
        ],
    }
    root = _fn(32, 48, "decoded")
    keep = _fn(102, 110)
    listing = _listing(root, _fn(82, 84), keep)

    def disasm(routines, sweep):
        assert routines == [80, 100, 120, 130] and not sweep
        result = _listing(
            root, _fn(80, 90), _fn(100, 105), _fn(120, 128), _fn(130, 139)
        )
        result["unresolved"] = [{"pc": 81, "op": "jump"}, {"pc": 101, "op": "jump"}]
        result["errors"] = [{"pc": 139, "error": "unknown instruction"}]
        return result

    issues = recover(SimpleNamespace(disasm=disasm), image, audit, listing)
    assert listing["routines"] == [
        root,
        _fn(80, 90, "referenced"),
        keep,
        _fn(120, 128, "referenced"),
        _fn(130, 139, "referenced"),
    ]
    assert listing["unresolved"] == [{"pc": 81, "op": "jump"}]
    assert listing["errors"][0]["pc"] == 139
    assert [(i.kind, i.address) for i in issues] == [("competing_code", 101)]


def test_residual_ranges():
    """An unexplained range is clipped to the data regions it overlaps."""
    data = [Data(0, bytes(5)), Data(12, bytes(16)), Data(32, bytes(8))]
    starts = [d.address for d in data]
    item = {"address": 2, "length": 32}
    assert list(remaining(item, data, starts)) == [(2, 3), (12, 16), (32, 2)]
    assert not list(remaining({"address": 8, "length": 2}, data, starts))


def _info(*words):
    properties = [{"data": value.to_bytes(2, "big")} for value in words]
    return {"objects": [{"properties": properties}], "map": {"high": 128}}


def test_property_table():
    """A property-table routine displaces the stranded candidate it overlaps."""
    image = bytearray(256)
    image[0] = 5
    image[64:76] = bytes.fromhex("0011 02 0020 0012 02 0030 0000")
    audit = {
        "length": len(image),
        "conflicts": [],
        "stranded_routines": [{"address": 200}],
        "spans": [
            {"address": 0, "kind": "header", "length": 64},
            {"address": 64, "kind": "data", "length": 64},
        ],
    }
    listing = _listing(_fn(128, 142), _fn(200, 206))
    listing["xrefs"] = {"strings": {}}

    def disasm(routines, sweep):
        assert routines == [192] and not sweep
        return _listing(_fn(192, 204))

    story = SimpleNamespace(disasm=disasm)
    assert not recover(story, image, audit, listing, _info(63, 0))
    image[71] = 1
    assert not recover(story, image, audit, listing, _info(64))
    image[71] = 2
    issues = recover(story, image, audit, listing, _info(64))
    assert {r["address"] for r in listing["routines"]} == {128, 192}
    assert [(i.kind, i.address) for i in issues] == [
        ("displaced_candidate", 204),
        ("displaced_candidate", 205),
    ]


def _body(address, **fields):
    op = {
        "pc": address + 1,
        "next": address + 3,
        "operands": [],
        "store": None,
        "successors": [],
    }
    op.update(fields)
    return {
        "address": address,
        "entry": address + 1,
        "locals": [],
        "code": [op],
        "basis": "decoded",
    }


def test_single_property_callbacks():
    """Property words become callbacks only for closed bodies clear of known code."""
    image = bytes([5]) + bytes(255)
    listing = _listing(_fn(128, 140))
    listing["xrefs"] = {"strings": {"208": [129]}}

    def disasm(routines, sweep):
        assert routines == [132, 144, 148, 152, 156, 160] and not sweep
        return _listing(
            _body(132),
            _body(144, successors=[145]),
            _body(148, store=1),
            _body(152, operands=[{"variable": 3}]),
            _body(156, successors=[181]),
            _body(160),
        )

    callbacks(
        SimpleNamespace(disasm=disasm),
        image,
        listing,
        _info(0, 32, 33, 36, 37, 38, 39, 40, 52),
    )
    assert [(fn["address"], fn["basis"]) for fn in listing["routines"]] == [
        (128, "candidate"),
        (144, "property"),
        (160, "property"),
    ]


def test_property_call_closure():
    """A callback is kept only when every routine it calls is also valid."""
    image = bytes([5]) + bytes(255)
    listing = _listing(_fn(128, 140))
    listing["xrefs"] = {"strings": {}}

    def disasm(routines, sweep):
        assert routines == [144, 148, 160, 164, 168] and not sweep
        return _listing(
            _body(144, call=180),
            _body(148, call=184),
            _body(160, call=128),
            _body(164, next=170),
            _body(168),
            _body(180, call=144),
            _body(184, call=232),
        )

    callbacks(SimpleNamespace(disasm=disasm), image, listing, _info(36, 37, 40, 41, 42))
    assert [fn["address"] for fn in listing["routines"]] == [128, 144, 160, 180]
