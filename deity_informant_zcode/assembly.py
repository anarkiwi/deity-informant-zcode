"""Encode layout-preserving Z-machine operations from semantic operands."""

from deity_informant_ir.layout import Location, Op

from .layout_ir import KINDS

# Encoding fields projected from dezorkify src/opcode.rs (f12b6b4, Apache-2.0).
# Name, class, slot, first and last version, store/branch/text/double-type flags.
_FORMS = {}
for _name, _kind, _number, _first, _last, _flags in (
    ("je", "TWO", 1, 3, 8, "B"),
    ("jl", "TWO", 2, 3, 8, "B"),
    ("jg", "TWO", 3, 3, 8, "B"),
    ("dec_chk", "TWO", 4, 3, 8, "B"),
    ("inc_chk", "TWO", 5, 3, 8, "B"),
    ("jin", "TWO", 6, 3, 8, "B"),
    ("test", "TWO", 7, 3, 8, "B"),
    ("or", "TWO", 8, 3, 8, "S"),
    ("and", "TWO", 9, 3, 8, "S"),
    ("test_attr", "TWO", 10, 3, 8, "B"),
    ("set_attr", "TWO", 11, 3, 8, ""),
    ("clear_attr", "TWO", 12, 3, 8, ""),
    ("store", "TWO", 13, 3, 8, ""),
    ("insert_obj", "TWO", 14, 3, 8, ""),
    ("loadw", "TWO", 15, 3, 8, "S"),
    ("loadb", "TWO", 16, 3, 8, "S"),
    ("get_prop", "TWO", 17, 3, 8, "S"),
    ("get_prop_addr", "TWO", 18, 3, 8, "S"),
    ("get_next_prop", "TWO", 19, 3, 8, "S"),
    ("add", "TWO", 20, 3, 8, "S"),
    ("sub", "TWO", 21, 3, 8, "S"),
    ("mul", "TWO", 22, 3, 8, "S"),
    ("div", "TWO", 23, 3, 8, "S"),
    ("mod", "TWO", 24, 3, 8, "S"),
    ("call_2s", "TWO", 25, 4, 8, "S"),
    ("call_2n", "TWO", 26, 5, 8, ""),
    ("set_colour", "TWO", 27, 5, 8, ""),
    ("throw", "TWO", 28, 5, 8, ""),
    ("jz", "ONE", 0, 3, 8, "B"),
    ("get_sibling", "ONE", 1, 3, 8, "SB"),
    ("get_child", "ONE", 2, 3, 8, "SB"),
    ("get_parent", "ONE", 3, 3, 8, "S"),
    ("get_prop_len", "ONE", 4, 3, 8, "S"),
    ("inc", "ONE", 5, 3, 8, ""),
    ("dec", "ONE", 6, 3, 8, ""),
    ("print_addr", "ONE", 7, 3, 8, ""),
    ("call_1s", "ONE", 8, 4, 8, "S"),
    ("remove_obj", "ONE", 9, 3, 8, ""),
    ("print_obj", "ONE", 10, 3, 8, ""),
    ("ret", "ONE", 11, 3, 8, ""),
    ("jump", "ONE", 12, 3, 8, ""),
    ("print_paddr", "ONE", 13, 3, 8, ""),
    ("load", "ONE", 14, 3, 8, "S"),
    ("not", "ONE", 15, 3, 4, "S"),
    ("not", "VAR", 24, 5, 8, "S"),
    ("call_1n", "ONE", 15, 5, 8, ""),
    ("rtrue", "ZERO", 0, 3, 8, ""),
    ("rfalse", "ZERO", 1, 3, 8, ""),
    ("print", "ZERO", 2, 3, 8, "T"),
    ("print_ret", "ZERO", 3, 3, 8, "T"),
    ("nop", "ZERO", 4, 3, 8, ""),
    ("save", "ZERO", 5, 3, 3, "B"),
    ("save", "ZERO", 5, 4, 4, "S"),
    ("save", "EXT", 0, 5, 8, "S"),
    ("restore", "ZERO", 6, 3, 3, "B"),
    ("restore", "ZERO", 6, 4, 4, "S"),
    ("restore", "EXT", 1, 5, 8, "S"),
    ("restart", "ZERO", 7, 3, 8, ""),
    ("ret_popped", "ZERO", 8, 3, 8, ""),
    ("pop", "ZERO", 9, 3, 4, ""),
    ("pop", "EXT", 21, 4, 4, ""),
    ("catch", "ZERO", 9, 5, 8, "S"),
    ("quit", "ZERO", 10, 3, 8, ""),
    ("new_line", "ZERO", 11, 3, 8, ""),
    ("show_status", "ZERO", 12, 3, 3, ""),
    ("legacy_status", "ZERO", 12, 4, 8, ""),
    ("verify", "ZERO", 13, 3, 8, "B"),
    ("piracy", "ZERO", 15, 5, 8, "B"),
    ("call", "VAR", 0, 3, 3, "S"),
    ("call_vs", "VAR", 0, 4, 8, "S"),
    ("storew", "VAR", 1, 3, 8, ""),
    ("storeb", "VAR", 2, 3, 8, ""),
    ("put_prop", "VAR", 3, 3, 8, ""),
    ("sread", "VAR", 4, 3, 3, ""),
    ("sread", "VAR", 4, 4, 4, ""),
    ("aread", "VAR", 4, 5, 8, "S"),
    ("print_char", "VAR", 5, 3, 8, ""),
    ("print_num", "VAR", 6, 3, 8, ""),
    ("random", "VAR", 7, 3, 8, "S"),
    ("push", "VAR", 8, 3, 8, ""),
    ("pull", "VAR", 9, 3, 5, ""),
    ("pull", "VAR", 9, 6, 6, "S"),
    ("pull", "VAR", 9, 7, 8, ""),
    ("split_window", "VAR", 10, 3, 8, ""),
    ("set_window", "VAR", 11, 3, 8, ""),
    ("call_vs2", "VAR", 12, 4, 8, "SD"),
    ("erase_window", "VAR", 13, 4, 8, ""),
    ("erase_line", "VAR", 14, 4, 8, ""),
    ("set_cursor", "VAR", 15, 4, 8, ""),
    ("get_cursor", "VAR", 16, 4, 8, ""),
    ("set_text_style", "VAR", 17, 4, 8, ""),
    ("buffer_mode", "VAR", 18, 4, 8, ""),
    ("output_stream", "VAR", 19, 3, 8, ""),
    ("input_stream", "VAR", 20, 3, 8, ""),
    ("sound_effect", "VAR", 21, 3, 8, ""),
    ("read_char", "VAR", 22, 4, 8, "S"),
    ("scan_table", "VAR", 23, 4, 8, "SB"),
    ("call_vn", "VAR", 25, 5, 8, ""),
    ("call_vn2", "VAR", 26, 5, 8, "D"),
    ("tokenise", "VAR", 27, 5, 8, ""),
    ("encode_text", "VAR", 28, 5, 8, ""),
    ("copy_table", "VAR", 29, 5, 8, ""),
    ("print_table", "VAR", 30, 5, 8, ""),
    ("check_arg_count", "VAR", 31, 5, 8, "B"),
    ("log_shift", "EXT", 2, 5, 8, "S"),
    ("art_shift", "EXT", 3, 5, 8, "S"),
    ("set_font", "EXT", 4, 5, 8, "S"),
    ("draw_picture", "EXT", 5, 6, 6, ""),
    ("picture_data", "EXT", 6, 6, 6, "B"),
    ("erase_picture", "EXT", 7, 6, 6, ""),
    ("set_margins", "EXT", 8, 6, 6, ""),
    ("save_undo", "EXT", 9, 5, 8, "S"),
    ("restore_undo", "EXT", 10, 5, 8, "S"),
    ("print_unicode", "EXT", 11, 5, 8, ""),
    ("check_unicode", "EXT", 12, 5, 8, "S"),
    ("set_true_colour", "EXT", 13, 5, 8, ""),
    ("move_window", "EXT", 16, 6, 6, ""),
    ("window_size", "EXT", 17, 6, 6, ""),
    ("window_style", "EXT", 18, 6, 6, ""),
    ("get_wind_prop", "EXT", 19, 6, 6, "S"),
    ("scroll_window", "EXT", 20, 6, 6, ""),
    ("pop_stack", "EXT", 21, 6, 6, ""),
    ("read_mouse", "EXT", 22, 6, 6, ""),
    ("mouse_window", "EXT", 23, 6, 6, ""),
    ("push_stack", "EXT", 24, 6, 6, "B"),
    ("put_wind_prop", "EXT", 25, 6, 6, ""),
    ("print_form", "EXT", 26, 6, 6, ""),
    ("make_menu", "EXT", 27, 6, 6, "B"),
    ("picture_table", "EXT", 28, 6, 6, ""),
    ("buffer_screen", "EXT", 29, 6, 6, "S"),
):
    for _version in range(_first, _last + 1):
        _FORMS.setdefault((_version, _name), []).append((_kind, _number, _flags))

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
