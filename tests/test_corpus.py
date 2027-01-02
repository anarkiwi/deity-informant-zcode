"""The synthetic story assembler and the reference projection."""

import csv
import struct

import pytest

from deity_informant_ir import layout, reference as ir

from deity_informant_zcode import Z3, reference, survey
from deity_informant_zcode.corpus import (
    Case,
    Ref,
    V,
    frame_bytes,
    ins,
    label,
    routine,
    story,
    zchars,
    ztext,
)


def test_packed_text():
    """Packed text."""
    assert zchars([13, 10, 17]) == bytes([0xB5, 0x51])
    assert zchars([]) == bytes([0x94, 0xA5])
    assert ztext("hello") == struct.pack(
        ">2H", 13 << 10 | 10 << 5 | 17, 0x8000 | 17 << 10 | 20 << 5 | 5
    )
    assert ztext("A 1\n~") == zchars([4, 6, 0, 5, 9, 5, 7, 5, 6, 3, 30])


def test_story_header_and_labels():
    """Story header and labels."""
    items = [
        label("main"),
        ins("call", Ref("twice"), 2, store=16),
        label("stop"),
        ins("quit"),
        routine("twice", 0),
        ins("add", V(1), V(1), store=0),
        ins("ret_popped"),
    ]
    built = story(3, items, data=b"\x01\x02")
    data = built.data
    assert data[0] == 3 and built["globals"] == 0x40
    assert int.from_bytes(data[6:8], "big") == built["main"]
    assert int.from_bytes(data[0x1A:0x1C], "big") * 2 == len(data)
    assert int.from_bytes(data[0x1C:0x1E], "big") == sum(data[0x40:]) & 0xFFFF
    assert data[built["data"] : built["data"] + 2] == b"\x01\x02"
    assert built["twice"] % 2 == 0 and data[built["twice"]] == 1
    assert data[built["main"] + 2 : built["main"] + 4] == (
        built["twice"] // 2
    ).to_bytes(2, "big")
    with pytest.raises(ValueError, match="cannot encode"):
        story(3, [label("main"), ins("call_1n", 1)])


def test_case_image_and_frames():
    """Case image and frames."""
    built = story(3, [label("main"), label("stop"), ins("quit")])
    case = Case("empty", built, stack_bytes=256)
    image = case.image()
    assert case.base == 1 << 16 and len(image) == case.base + 64 + 256
    assert image[: len(built.data)] == built.data
    top, frame, base, streams = struct.unpack_from("<4I", case.registers)
    assert (top, frame, base, streams) == (
        case.base + 76,
        case.base + 64,
        case.base + 64,
        case.base,
    )
    assert image[frame : frame + 12] == frame_bytes(0, 0, None, 0)
    assert frame_bytes(
        0x123456, 0x10040, 5, 2, local=(1, 2), stack=(0xABCD,)
    ) == bytes.fromhex("00123456 00010040 05 00 02 02 0001 0002 abcd")


def test_reference_reports_a_story_that_does_not_end_its_turn():
    """Reference reports a story that does not end its turn."""
    built = story(3, [label("main"), ins("jump", Ref("main"))])
    with pytest.raises(ValueError, match="stopped at"):
        list(reference.run(Case("loops", built, limit=9)))
    with pytest.raises(TimeoutError):
        list(reference.replay(Case("loops", built, steps=9)))


def test_projection_counts_the_open_memory_streams():
    """Projection counts the open memory streams."""
    items = [
        label("main"),
        ins("output_stream", 3, Ref("data", "byte")),
        ins("print", text=ztext("kept")),
        ins("quit"),
    ]
    case = Case("open", story(3, items, data=bytes(8)))
    expected, found = list(reference.run(case)), list(reference.replay(case))
    assert found == expected and found[0].text == ""
    for register in (8, 12):
        registers = bytearray(case.registers)
        registers[register] += 1
        result = ir.Result(0, bytes(registers), case.image(), (), 0)
        with pytest.raises(ValueError, match="a replay keeps"):
            reference.project(case, result)
    assert Z3.version == case.story.version


def test_survey_exports_a_layout_for_each_story(tmp_path, monkeypatch):
    """Survey exports a layout for each story and fails on a file that is none."""
    stories = tmp_path / "stories"
    stories.mkdir()
    built = story(5, [label("main"), ins("print", text=ztext("hi")), ins("quit")])
    (stories / "tiny.z5").write_bytes(built.data)
    argv = [
        "survey",
        str(stories),
        str(tmp_path / "a.csv"),
        "--layout-dir",
        str(tmp_path / "a"),
    ]
    monkeypatch.setattr("sys.argv", argv)
    survey.main()
    rows = list(csv.DictReader((tmp_path / "a.csv").open(encoding="utf8")))
    assert [(row["story"], row["status"], row["version"]) for row in rows] == [
        ("tiny.z5", "ok", "5")
    ]
    decoded = layout.decode((tmp_path / "a" / "tiny.z5.json").read_bytes())
    assert decoded.entry == built["main"] and decoded.size == len(built.data)
    (stories / "broken.z5").write_bytes(b"\x05")
    argv[2:5:2] = str(tmp_path / "b.csv"), str(tmp_path / "b")
    with pytest.raises(SystemExit, match="1 of 2 stories failed"):
        survey.main()
    with pytest.raises(SystemExit):
        survey.main()
