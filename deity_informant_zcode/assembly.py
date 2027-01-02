"""Encode layout-preserving Z-machine operations from semantic operands."""

from deity_informant_ir.layout import Location, Op

from ._opcodes import FORMS as _FORMS
from .layout_ir import KINDS

_TYPES = {"large": 0, "small": 1, "variable": 2}


def _operands(operands):
    tags = []
    payload = bytearray()
    for operand in operands:
        ((kind, value),) = operand.items()
        if kind not in _TYPES or not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"invalid operand {operand}")
        tags.append(_TYPES[kind])
        try:
            payload.extend(value.to_bytes(2 if kind == "large" else 1, "big"))
        except OverflowError as exc:
            raise ValueError(f"operand out of range {operand}") from exc
    return tags, bytes(payload)


def _headers(form, tags, name):
    kind, number, flags = form
    if kind == "ZERO":
        if not tags:
            yield "zero", bytes([0xB0 | number])
        return
    if kind == "ONE":
        if len(tags) == 1:
            yield "one", bytes([0x80 | tags[0] << 4 | number])
        return
    if kind == "TWO":
        if len(tags) < 2 or (len(tags) > 2 and name != "je"):
            return
        if len(tags) == 2 and 0 not in tags:
            yield "two", bytes([number | (tags[0] - 1) << 6 | (tags[1] - 1) << 5])
        label, prefix = "variable_two", bytes([0xC0 | number])
    elif kind == "EXT":
        label, prefix = "extended", bytes([0xBE, number])
    else:
        label, prefix = "wide" if "D" in flags else "variable", bytes([0xE0 | number])
    count = 8 if "D" in flags else 4
    if len(tags) > count or (name == "pop" and tags):
        return
    types = 0
    for tag in tags + [3] * (count - len(tags)):
        types = types << 2 | tag
    yield label, prefix + types.to_bytes(count // 4, "big")


def _branch(branch, following):
    target = branch["to"]
    if not isinstance(branch["when"], bool):
        raise ValueError("invalid branch polarity")
    sense = int(branch["when"]) << 7
    if target in ("rfalse", "rtrue"):
        offset = int(target == "rtrue")
    elif (
        isinstance(target, int)
        and not isinstance(target, bool)
        and target >= 0
        and target - following + 2 not in (0, 1)
    ):
        offset = target - following + 2
    else:
        raise ValueError("invalid branch target")
    if not -8192 <= offset < 8192:
        raise ValueError("branch out of range")
    result = {2: ((sense << 8) | (offset & 0x3FFF)).to_bytes(2, "big")}
    if 0 <= offset < 64:
        result[1] = bytes([sense | 0x40 | offset])
    return result


def _suffixes(flags, instruction, text, branch_width):
    store = instruction.get("store")
    branch = instruction.get("branch")
    if ("S" in flags) != (store is not None) or ("B" in flags) != (branch is not None):
        raise ValueError("incorrect store or branch")
    if (
        ("T" in flags) != bool(text)
        or len(text) % 2
        or (text and (not text[-2] & 128 or any(b & 128 for b in text[:-2:2])))
    ):
        raise ValueError("incorrect packed text")
    if branch_width is not None and (branch is None or branch_width not in (1, 2)):
        raise ValueError("invalid branch width")
    prefix = b"" if store is None else bytes([store])
    branches = {0: b""} if branch is None else _branch(branch, instruction["next"])
    return {
        len(prefix) + width + len(text): prefix + suffix + text
        for width, suffix in branches.items()
        if branch_width is None or width == branch_width
    }


def assemble(
    version: int,
    instruction: dict,
    *,
    text: bytes = b"",
    branch_width: int | None = None,
) -> bytes:
    """Encode a dezorkify disassembly record. Branch width is in bytes.

    For 2OP instructions with two single-byte operands and a short-reachable
    target, specify branch_width or instruction["form"] if size is ambiguous.
    Supply packed inline text, including the final word's stop bit.
    """
    name = instruction["op"]
    forms = _FORMS.get((version, name))
    if not forms:
        raise ValueError(f"unavailable operation {name} in version {version}")
    size = instruction["next"] - instruction["pc"]
    tags, payload = _operands(instruction["operands"])
    candidates = []
    for form in forms:
        endings = _suffixes(form[2], instruction, text, branch_width)
        for label, header in _headers(form, tags, name):
            remaining = size - len(header) - len(payload)
            if instruction.get("form", label) == label and remaining in endings:
                candidates.append(header + payload + endings[remaining])
    if not candidates:
        raise ValueError(f"inconsistent layout for {name} at {instruction['pc']}")
    if len(candidates) != 1:
        raise ValueError("ambiguous encoding requires branch_width")
    return candidates[0]


_NAMES = {
    kind: name for name, kind in KINDS.items() if kind not in ("call", "read_line")
}
_CALLS = {
    "one": ("call_1n", "call_1s"),
    "two": ("call_2n", "call_2s"),
    "variable_two": ("call_2n", "call_2s"),
    "variable": ("call_vn", "call_vs"),
    "wide": ("call_vn2", "call_vs2"),
}


def _name(version, op):
    if op.kind in KINDS and KINDS[op.kind] != op.kind:
        raise ValueError("expected normalized operation")
    if op.kind == "read_line":
        return "sread" if version < 5 else "aread"
    if op.kind == "call":
        if version == 3:
            return "call"
        if op.attrs.get("form") not in _CALLS:
            raise ValueError("invalid call form")
        return _CALLS[op.attrs["form"]][op.output is not None]
    return _NAMES.get(op.kind, op.kind)


def _variable(loc: Location):
    limits = {"stack": (0, 1), "local": (1, 15), "global": (16, 240)}
    base, count = limits.get(loc.kind, (0, 0))
    if loc.width != 8 or not 0 <= loc.value < count:
        raise ValueError("invalid variable")
    return base + loc.value


def _input(loc):
    if loc.kind != "const":
        return {"variable": _variable(loc)}
    if loc.width not in (8, 16):
        raise ValueError("invalid constant width")
    return {"small" if loc.width == 8 else "large": loc.value}


def encode(version: int, op: Op, *, text: bytes = b"") -> bytes:
    """Encode a normalized layout operation at its assigned address."""
    record = {
        "pc": op.pc,
        "next": op.pc + op.size,
        "op": _name(version, op),
        "operands": [_input(loc) for loc in op.inputs],
        "store": None if op.output is None else _variable(op.output),
    }
    if "form" in op.attrs:
        record["form"] = op.attrs["form"]
    branch = op.branch
    if branch is None:
        return assemble(version, record, text=text)
    if (
        branch.width not in (8, 16)
        or (branch.target is None) == (branch.result is None)
        or branch.result not in (None, 0, 1)
    ):
        raise ValueError("invalid branch")
    record["branch"] = {
        "when": branch.when,
        "to": (
            branch.target
            if branch.target is not None
            else ("rtrue" if branch.result else "rfalse")
        ),
    }
    return assemble(version, record, text=text, branch_width=branch.width // 8)
