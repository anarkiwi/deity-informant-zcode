"""Synthetic stories assembled from symbolic instructions, as bounded replay cases."""

from dataclasses import dataclass, field
import struct

from ._frames import LOCALS
from ._ir import FRAME, REGISTER_BYTES, FP, S3P, SB, SP
from .assembly import assemble

STREAMS = 16
SCALE = {3: 2, 4: 4, 5: 4, 7: 4, 8: 8}
_ROWS = (
    "abcdefghijklmnopqrstuvwxyz",
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "  0123456789.,!?_#'\"/\\-:()",
)


@dataclass(frozen=True, slots=True)
class V:
    """A variable operand: 0 the stack, 1 to 15 locals, 16 and above globals."""

    number: int


@dataclass(frozen=True, slots=True)
class Ref:
    """The address of a label: packed for a call or a string, or a jump offset."""

    label: str
    kind: str = "packed"


def zchars(codes):
    """Pack Z-characters into words, padded with 5 and ended by the stop bit."""
    codes = list(codes) + [5] * (-len(codes) % 3 or (0 if codes else 3))
    words = [
        codes[i] << 10 | codes[i + 1] << 5 | codes[i + 2]
        for i in range(0, len(codes), 3)
    ]
    words[-1] |= 0x8000
    return struct.pack(f">{len(words)}H", *words)


def ztext(string):
    """Encode text with the default alphabets and ten-bit escapes."""
    codes = []
    for char in string:
        row = next(
            (i for i, letters in enumerate(_ROWS) if char in letters and char != " "), 3
        )
        if char == " ":
            codes.append(0)
        elif char == "\n":
            codes += [5, 7]
        elif row == 3:
            codes += [5, 6, ord(char) >> 5, ord(char) & 31]
        else:
            codes += [3 + row] * bool(row) + [6 + _ROWS[row].index(char)]
    return zchars(codes)


def _operand(value, labels):
    if isinstance(value, V):
        return {"variable": value.number}
    if isinstance(value, Ref):
        return {"large": labels[value.label](value.kind) if labels else 0}
    return {"small" if 0 <= value < 256 else "large": value & 0xFFFF}


def _encode(version, item, pc, labels):
    name, operands, options = item
    record = {
        "pc": pc,
        "op": name,
        "operands": [_operand(value, labels) for value in operands],
        "store": options.get("store"),
    }
    if "to" in options:
        target = options["to"]
        if isinstance(target, str) and target not in ("rtrue", "rfalse"):
            target = labels[target]("byte") if labels else pc + 100
        record["branch"] = {"when": options.get("when", True), "to": target}
    packed = options.get("text", b"")
    for size in range(1, 24 + len(packed)):
        record["next"] = pc + size
        try:
            if name == "jump" and labels:
                offset = labels[operands[0].label]("byte") - pc - size + 2
                record["operands"] = [{"large": offset & 0xFFFF}]
            width = 2 if "to" in options else None
            return assemble(version, record, text=packed, branch_width=width)
        except ValueError:
            continue
    raise ValueError(f"cannot encode {name}")


def ins(name, *operands, **options):
    """An instruction: ``store`` a variable number, ``to`` a label with ``when``, ``text``."""
    return name, operands, options


def routine(name, *defaults):
    """A routine header with one default for each local."""
    return "routine", name, defaults


def label(name):
    """A name for the address of what follows."""
    return "label", name, ()


def text(name, data):
    """A packed string in high memory."""
    return "text", name, data


@dataclass(frozen=True, slots=True)
class Story:
    """An assembled story and the addresses of its labels and tables."""

    data: bytes = field(repr=False)
    labels: dict
    version: int

    def __getitem__(self, name):
        return self.labels[name]


def _objects(version, objects, at):
    """An object table with zero defaults. Each object is (attributes, parent, sibling, child,
    name, properties), with properties as ``{number: bytes}``."""
    small = version == 3
    table = bytearray(62 if small else 126)
    lists = bytearray()
    start = at + len(table) + len(objects) * (9 if small else 14)
    for attributes, parent, sibling, child, name, properties in objects:
        where = start + len(lists)
        if small:
            table += attributes.to_bytes(4, "big") + bytes((parent, sibling, child))
        else:
            table += attributes.to_bytes(6, "big") + struct.pack(
                ">3H", parent, sibling, child
            )
        table += where.to_bytes(2, "big")
        lists += bytes([len(name) // 2]) + name
        for number in sorted(properties, reverse=True):
            value = properties[number]
            if small:
                lists.append((len(value) - 1) << 5 | number)
            elif len(value) > 2:
                lists += bytes((0x80 | number, 0x80 | len(value) & 63))
            else:
                lists.append((len(value) - 1) << 6 | number)
            lists += value
        lists.append(0)
    return bytes(table + lists)


def _layout(version, items, base, labels):
    """Code and strings from ``base``, with the address of each label."""
    found, out, align = {}, bytearray(), SCALE[version]
    for item in items:
        kind = item[0]
        pc = base + len(out)
        if kind in ("routine", "text"):
            out += bytes(-pc % align)
            pc = base + len(out)
        if kind in ("routine", "text", "label"):
            found[item[1]] = pc
        if kind == "routine":
            out.append(len(item[2]))
            if version < 5:
                out += struct.pack(f">{len(item[2])}H", *item[2])
        elif kind == "text":
            out += item[2]
        elif kind != "label":
            out += _encode(version, item, pc, labels)
    return bytes(out), found


def story(  # pylint: disable=too-many-arguments,too-many-locals
    version, items, *, objects=(), abbreviations=(), data=b"", alphabet=b"", words=b""
):
    """Assemble a story whose execution starts at the label ``main``.

    ``data`` is dynamic memory at the label ``data``. ``abbreviations`` are packed strings,
    and ``words`` is a whole dictionary.
    """
    places = {"globals": 0x40}
    body = bytearray(0x40 + 480)
    for name, part in (
        ("objects", _objects(version, objects, len(body))),
        ("data", data),
    ):
        places[name] = len(body)
        body += part
    places["abbreviations"] = len(body)
    body += bytes(2 * 96)
    static = len(body)
    for i, string in enumerate(abbreviations):
        body += bytes(len(body) % 2)
        struct.pack_into(">H", body, places["abbreviations"] + 2 * i, len(body) // 2)
        body += string
    places["alphabet"] = len(body) if alphabet else 0
    body += alphabet
    places["dictionary"] = len(body)
    body += words or bytes((0, 7 if version == 3 else 9, 0, 0))
    body += bytes(-len(body) % 8)
    base = len(body)
    _, found = _layout(version, items, base, None)
    scale, offset = SCALE[version], base * (version == 7)

    def resolve(address):
        return lambda kind: address if kind == "byte" else (address - offset) // scale

    known = {**places, **found}
    code, found = _layout(
        version, items, base, {k: resolve(v) for k, v in known.items()}
    )
    body += code + bytes(-(len(body) + len(code)) % 8)
    body[0] = version
    fields = {
        4: base,
        6: found["main"],
        8: "dictionary",
        10: "objects",
        12: "globals",
        14: static,
    }
    fields.update(
        {0x18: "abbreviations", 0x1A: len(body) // (8 if version > 5 else scale)}
    )
    fields.update({0x28: offset // 8, 0x2A: offset // 8})
    if version >= 5:
        fields[0x34] = "alphabet"
    for offset, value in fields.items():
        struct.pack_into(
            ">H", body, offset, places[value] if isinstance(value, str) else value
        )
    struct.pack_into(">H", body, 0x1C, sum(body[0x40:]) & 0xFFFF)
    return Story(bytes(body), {**places, **found}, version)


@dataclass(frozen=True, slots=True)
class Case:  # pylint: disable=too-many-instance-attributes
    """A story run from its start until it quits or its script is over, with the lines, keys
    and random draws that its host gives. ``limit`` bounds the instructions of a turn, and
    ``steps`` the steps of a run on the provider, which takes several for some instructions.
    """

    name: str
    story: Story
    lines: tuple[str, ...] = ()
    keys: tuple[int, ...] = ()
    draws: tuple[int, ...] = ()
    limit: int = 100_000
    steps: int = 10_000_000
    stack_bytes: int = 4096

    @property
    def base(self):
        """The private region: stream records, then frames and evaluation stacks."""
        return max(1 << 16, len(self.story.data) + (-len(self.story.data) % 256))

    @property
    def entry(self):
        """The address of the first instruction."""
        return int.from_bytes(self.story.data[6:8], "big")

    def image(self, memory=None):
        """The story, with ``memory`` as its start, and the outermost frame."""
        data = bytearray(self.base + 4 * STREAMS + self.stack_bytes)
        data[: len(self.story.data)] = self.story.data
        data[: len(memory or b"")] = memory or b""
        data[self.base + 4 * STREAMS + 9] = 1
        return bytes(data)

    @property
    def registers(self):
        """The register file before the first instruction."""
        frame = self.base + 4 * STREAMS
        data = bytearray(REGISTER_BYTES)
        for register, value in (
            (SP, frame + FRAME),
            (FP, frame),
            (SB, frame),
            (S3P, self.base),
        ):
            struct.pack_into("<I", data, register.offset, value)
        return bytes(data)


def frame_bytes(resume, caller, store, arguments, *, local=(), stack=()):
    """One frame as the provider lays it out."""
    head = struct.pack(
        ">II4B", resume, caller, store or 0, store is None, arguments, len(local)
    )
    return head + struct.pack(f">{len(local) + len(stack)}H", *local, *stack)


__all__ = [
    "LOCALS",
    "Case",
    "Ref",
    "Story",
    "V",
    "frame_bytes",
    "ins",
    "label",
    "routine",
]
__all__ += ["story", "text", "zchars", "ztext"]
