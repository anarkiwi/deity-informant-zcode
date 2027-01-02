"""Recover independently grounded call targets without shrinking prior code."""

from types import SimpleNamespace

from deity_informant_ir.layout import Data

from deity_informant_zcode.recovery import recover, remaining


def _fn(address, end, basis="candidate"):
    entry = address + 1
    return dict(
        entry=entry, address=address, basis=basis, code=[dict(pc=entry, next=end)]
    )


def _listing(*routines):
    return dict(routines=list(routines), unresolved=[], errors=[])


def _conflict(address, ground="named"):
    return dict(address=address, ground=ground, conflict="call")


def test_follow_named_calls():
    image = bytes(160) + b"\x10" + bytes(39)
    audit = dict(
        length=len(image),
        conflicts=[
            _conflict(16),
            _conflict(80),
            _conflict(100),
            _conflict(120),
            _conflict(130),
            _conflict(140, "stranded"),
            _conflict(160),
            _conflict(204),
        ],
        spans=[
            dict(address=0, kind="table"),
            dict(address=64, kind="unexplained"),
            dict(address=128, kind="text"),
        ],
    )
    root = _fn(32, 48, "decoded")
    keep = _fn(102, 110)
    listing = _listing(root, _fn(82, 84), keep)

    def disasm(routines, sweep):
        assert routines == [80, 100, 120, 130] and not sweep
        result = _listing(
            root, _fn(80, 90), _fn(100, 105), _fn(120, 128), _fn(130, 139)
        )
        result["unresolved"] = [dict(pc=81, op="jump"), dict(pc=101, op="jump")]
        result["errors"] = [dict(pc=139, error="unknown instruction")]
        return result

    issues = recover(SimpleNamespace(disasm=disasm), image, audit, listing)
    assert listing["routines"] == [
        root,
        _fn(80, 90, "referenced"),
        keep,
        _fn(120, 128, "referenced"),
        _fn(130, 139, "referenced"),
    ]
    assert listing["unresolved"] == [dict(pc=81, op="jump")]
    assert listing["errors"][0]["pc"] == 139
    assert [(i.kind, i.address) for i in issues] == [("competing_code", 101)]


def test_residual_ranges():
    data = [Data(0, bytes(5)), Data(12, bytes(16)), Data(32, bytes(8))]
    starts = [d.address for d in data]
    item = dict(address=2, length=32)
    assert list(remaining(item, data, starts)) == [(2, 3), (12, 16), (32, 2)]
    assert not list(remaining(dict(address=8, length=2), data, starts))
