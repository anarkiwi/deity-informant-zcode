"""Synthetic stories by opcode class. Each runs from its start to the label ``stop``."""

from deity_informant_zcode.corpus import (
    Case,
    Ref,
    V,
    ins,
    label,
    routine,
    story,
    text,
    zchars,
    ztext,
)

DATA = Ref("data", "byte")


def arithmetic(_version):
    """Arithmetic, comparisons and branches."""
    yield [
        ins("add", 2, 3, store=16),
        ins("sub", V(16), 1000, store=17),
        ins("mul", V(17), V(16), store=18),
        ins("div", V(18), 7, store=19),
        ins("mod", V(18), 7, store=20),
        ins("div", 100, -7, store=21),
        ins("mod", -100, 7, store=22),
        ins("div", -32768, -1, store=35),
        ins("mod", -32768, -1, store=36),
        ins("or", V(16), 0xF0, store=0),
        ins("and", V(0), 0x3C, store=23),
        ins("push", 7),
        ins("push", 9),
        ins("je", V(0), 9, to="a", when=True),
        ins("store", 24, 99),
        label("a"),
        ins("jl", V(17), 0, to="b"),
        ins("store", 25, 99),
        label("b"),
        ins("jg", V(17), 0, to="c", when=False),
        ins("store", 26, 99),
        label("c"),
        ins("je", 5, 1, 2, 5, to="c2"),
        ins("store", 37, 99),
        label("c2"),
        ins("inc", 16),
        ins("dec", 17),
        ins("inc_chk", 16, 6, to="d"),
        ins("store", 27, 1),
        label("d"),
        ins("dec_chk", 0, 3, to="e"),
        ins("store", 28, 1),
        label("e"),
        ins("test", 0xFF, 0x0F, to="f"),
        ins("store", 31, 1),
        label("f"),
        ins("jz", V(31), to="g"),
        ins("store", 32, 1),
        label("g"),
        ins("jump", Ref("h")),
        ins("store", 34, 1),
        label("h"),
        ins("nop"),
    ], {}


def variables(version):
    """Memory words, variables by number and shifts."""
    yield [
        ins("storew", DATA, 1, 0x1234),
        ins("storeb", DATA, 5, 0xAB),
        ins("loadw", DATA, 1, store=29),
        ins("loadb", DATA, 2, store=30),
        ins("load", 29, store=0),
        ins("pull", 33),
        ins("push", 5),
        ins("push", 16),
        ins("store", V(0), 77),
        ins("push", 40),
        ins("inc", V(0)),
        ins("push", 3),
        ins("load", 0, store=41),
        ins("inc", 0),
        ins("store", 0, 21),
        ins("push", 8),
        ins("pull", 0),
        ins("push", 42),
        ins("load", V(0), store=43),
        ins("dec_chk", V(16), -5, to="n"),
        ins("store", 44, 1),
        label("n"),
        *([ins("pop")] if version < 5 else []),
    ], {"data": bytes(16)}
    if version >= 5:
        yield [
            ins("log_shift", 0x8001, 3, store=16),
            ins("log_shift", 0x8001, -3, store=17),
            ins("art_shift", 0x8001, -3, store=18),
            ins("art_shift", 0x7001, -3, store=19),
            ins("art_shift", 0x8001, -20, store=20),
            ins("art_shift", 3, 2, store=21),
            ins("store", 30, -2),
            ins("art_shift", 0x8F00, V(30), store=22),
            ins("log_shift", 0x8F00, V(30), store=23),
            ins("log_shift", 1, 17, store=24),
            ins("not", 0x0F0F, store=25),
        ], {}
    else:
        yield [ins("not", 0x0F0F, store=25)], {}


def calls(version):
    """Every call form, returns, argument counts, catch and throw."""
    call = "call" if version == 3 else "call_vs"
    body = [
        ins(call, Ref("double"), 21, store=16),
        ins(call, Ref("sum"), 1, 2, 3, store=17),
        ins(call, 0, 5, store=18),
        ins("store", 30, 0),
        ins(call, V(30), 5, store=19),
        ins("push", 4),
        ins(call, Ref("double"), V(0), store=0),
        ins(call, Ref("deep"), 3, store=20),
        ins("pull", 21),
        ins(call, Ref("popped"), store=22),
        ins(call, Ref("branches"), 0, store=23),
        ins(call, Ref("branches"), 1, store=24),
        ins(call, Ref("said"), store=25),
        ins("jump", Ref("stop")),
        routine("double", 0),
        ins("add", V(1), V(1), store=0),
        ins("ret", V(0)),
        routine("sum", 0, 0, 0, 7),
        ins("add", V(1), V(2), store=4),
        ins("add", V(4), V(3), store=4),
        ins("ret", V(4)),
        routine("deep", 0, 9),
        ins("jz", V(1), to="rtrue"),
        ins("dec", 1),
        ins("push", V(1)),
        ins(call, Ref("deep"), V(1), store=2),
        ins("add", V(2), V(0), store=2),
        ins("ret", V(2)),
        routine("popped"),
        ins("push", 31),
        ins("push", 32),
        ins("ret_popped"),
        routine("branches", 0),
        ins("jz", V(1), to="rfalse", when=False),
        ins("jz", V(1), to="rtrue"),
        ins("rfalse"),
        routine("said"),
        ins("print_ret", text=ztext("said")),
    ]
    yield body, {}
    if version >= 4:
        yield [
            ins("call_1s", Ref("one"), store=16),
            ins("call_2s", Ref("two"), 20, store=17),
            ins("call_vs2", Ref("many"), 1, 2, 3, 4, 5, 6, 7, store=18),
            ins("jump", Ref("stop")),
            routine("one", 5),
            ins("ret", V(1)),
            routine("two", 0, 3),
            ins("add", V(1), V(2), store=0),
            ins("ret_popped"),
            routine("many", *range(8)),
            ins("add", V(7), V(8), store=0),
            ins("ret_popped"),
        ], {}
    if version >= 5:
        yield [
            ins("call_1n", Ref("one")),
            ins("call_2n", Ref("two"), 20),
            ins("call_vn", Ref("two"), 1),
            ins("call_vn2", Ref("count"), 1, 2, 3, 4, 5),
            ins("call_vs", Ref("count"), 1, store=18),
            ins("call_vs", Ref("catcher"), store=19),
            ins("jump", Ref("stop")),
            routine("one", 0),
            ins("store", 20, 11),
            ins("rtrue"),
            routine("two", 0, 0),
            ins("add", V(1), V(21), store=21),
            ins("rtrue"),
            routine("count", 0, 0, 0, 0, 0),
            ins("check_arg_count", 5, to="rtrue"),
            ins("check_arg_count", 2, to="rfalse"),
            ins("check_arg_count", 1, to="one_given"),
            ins("ret", 9),
            label("one_given"),
            ins("ret", 8),
            routine("catcher", 0),
            ins("catch", store=1),
            ins("push", 1),
            ins("call_vs", Ref("thrower"), V(1), store=0),
            ins("ret", 2),
            routine("thrower", 0),
            ins("push", 6),
            ins("call_vs", Ref("inner"), V(1), store=0),
            ins("ret", 3),
            routine("inner", 0),
            ins("throw", 44, V(1)),
        ], {}


def _tree(version):
    name = ztext("box")
    wide = {5: b"\x12\x34", 4: b"\x07", 2: b"\xaa\xbb"}
    long = {} if version == 3 else {20: bytes(range(1, 6)), 40: bytes(64)}
    return (
        (1 << 31 if version == 3 else 1 << 47, 0, 0, 2, name, {**wide, **long}),
        (5, 1, 3, 0, ztext("a"), {3: b"\x01\x02"}),
        (0, 1, 4, 0, b"", {}),
        (0, 1, 0, 5, ztext("Cd"), {1: b"\x09"}),
        (0, 4, 0, 0, ztext("e"), {}),
        (0, 0, 0, 0, ztext("f"), {}),
    )


def objects(version):
    """Attributes and the object tree."""
    tree = {"objects": _tree(version)}
    yield [
        ins("test_attr", 1, 0, to="a"),
        ins("store", 16, 1),
        label("a"),
        ins("test_attr", 1, 1, to="b", when=False),
        ins("store", 17, 1),
        label("b"),
        ins("set_attr", 3, 9),
        ins("set_attr", 2, 31),
        ins("clear_attr", 2, 29),
        ins("get_parent", 5, store=18),
        ins("get_sibling", 2, store=19, to="c"),
        ins("store", 20, 1),
        label("c"),
        ins("get_child", 2, store=21, to="d"),
        ins("store", 22, 1),
        label("d"),
        ins("jin", 5, 4, to="e"),
        ins("store", 23, 1),
        label("e"),
        ins("get_child", 1, store=0, to="f"),
        label("f"),
        ins("get_sibling", V(0), store=24, to="g"),
        label("g"),
    ], tree
    yield [
        ins("remove_obj", 4),
        ins("insert_obj", 6, 1),
        ins("insert_obj", 2, 5),
        ins("remove_obj", 6),
        ins("remove_obj", 6),
        ins("insert_obj", 3, 4),
        ins("push", 5),
        ins("push", 1),
        ins("insert_obj", V(0), V(0)),
        ins("insert_obj", 4, 3),
        ins("insert_obj", 4, 0),
        ins("insert_obj", 0, 4),
        ins("remove_obj", 0),
        ins("set_attr", 0, 3),
        ins("set_attr", 2, 60),
        ins("test_attr", 0, 0, to="z"),
        ins("get_child", 0, store=25, to="z"),
        ins("get_parent", 0, store=26),
        ins("put_prop", 0, 5, 1),
        ins("print_obj", 0),
        label("z"),
    ], tree


def properties(version):
    """Property lists of each length form."""
    tree = {"objects": _tree(version)}
    items = [
        ins("get_prop", 1, 5, store=16),
        ins("get_prop", 1, 4, store=17),
        ins("get_prop", 1, 3, store=18),
        ins("get_prop", 2, 3, store=19),
        ins("get_prop_addr", 1, 2, store=20),
        ins("get_prop_addr", 1, 1, store=21),
        ins("get_prop_len", V(20), store=22),
        ins("get_prop_len", 0, store=23),
        ins("get_prop_addr", 1, 4, store=0),
        ins("get_prop_len", V(0), store=24),
        ins("get_next_prop", 1, 0, store=25),
        ins("get_next_prop", 1, 5, store=26),
        ins("get_next_prop", 1, 2, store=27),
        ins("get_next_prop", 3, 0, store=28),
        ins("put_prop", 1, 5, 0xBEEF),
        ins("put_prop", 1, 4, 0x1234),
        ins("push", 0x77),
        ins("push", 1),
        ins("push", 4),
        ins("put_prop", V(0), V(0), V(0)),
        ins("get_prop", 4, 1, store=29),
    ]
    if version > 3:
        items += [
            ins("get_prop_addr", 1, 20, store=30),
            ins("get_prop_len", V(30), store=31),
            ins("get_prop_addr", 1, 40, store=32),
            ins("get_prop_len", V(32), store=33),
            ins("get_next_prop", 1, 40, store=34),
            ins("get_prop", 1, 5, store=35),
        ]
    yield items, tree


def printing(version):
    """Packed text, abbreviations, escapes, names, numbers and alphabets."""
    shout = zchars([4, 13, 0, 5, 18, 5, 6, 3, 30])
    inner = ztext("the cat")
    yield [
        ins("print", text=ztext("Hello, World! 42\n")),
        ins("print", text=zchars([1, 0, 0, 2, 1, 4, 6, 4])),
        ins("print", text=zchars([5, 6, 2])),
        ins("print", text=zchars([6, 7, 1, 1])),
        ins("print_paddr", Ref("message")),
        ins("print_addr", DATA),
        ins("push", 1),
        ins("print_obj", V(0)),
        ins("print_obj", 3),
        ins("print_obj", 4),
        ins("print_char", 33),
        ins("new_line"),
        ins("print_num", -32768),
        ins("print_num", 0),
        ins("store", 16, 907),
        ins("print_num", V(16)),
        ins("print_num", -10),
        ins("jump", Ref("stop")),
        text("message", ztext("packed text") + zchars([7, 8])),
    ], {
        "objects": _tree(version),
        "abbreviations": [inner] + [shout] * 40,
        "data": ztext("in data"),
    }
    if version >= 5:
        alphabet = (
            bytes(range(65, 91))
            + bytes(range(97, 123))
            + b"  9876543210.,!?_#'\"/\\-:()"
        )
        yield [ins("print", text=zchars([6, 7, 4, 6, 5, 8, 5, 7, 5, 6, 3, 1]))], {
            "alphabet": alphabet
        }


def tables(version):
    """Table scans and copies."""
    if version < 4:
        return
    data = bytes([0, 5, 0, 9, 1, 44, 0, 9, 7, 7, 7, 7])
    yield [
        ins("scan_table", 9, DATA, 6, store=16, to="a"),
        ins("store", 17, 1),
        label("a"),
        ins("scan_table", 300, DATA, 3, store=18, to="b"),
        ins("store", 19, 1),
        label("b"),
        ins("scan_table", 2, DATA, 0, store=20, to="c"),
        label("c"),
        *(
            [
                ins("scan_table", 44, DATA, 12, 1, store=21, to="d"),
                ins("store", 22, 1),
                label("d"),
                ins("scan_table", 0x0707, DATA, 4, 0x83, store=23, to="e"),
                label("e"),
            ]
            if version >= 5
            else []
        ),
    ], {"data": data}
    if version >= 5:
        yield [
            ins("add", DATA, 2, store=16),
            ins("add", DATA, 6, store=17),
            ins("copy_table", DATA, V(16), 6),
            ins("copy_table", V(17), DATA, 4),
            ins("copy_table", DATA, V(16), -6),
            ins("copy_table", V(17), 0, 3),
            ins("copy_table", DATA, V(17), 0),
        ], {"data": bytes(range(1, 17))}


def streams(_version):
    """Nested memory streams."""
    yield [
        ins("output_stream", 3, DATA),
        ins("print", text=ztext("ab")),
        ins("add", DATA, 8, store=16),
        ins("output_stream", 3, V(16)),
        ins("print_num", -7),
        ins("output_stream", -3),
        ins("print_char", 99),
        ins("new_line"),
        ins("store", 17, -3),
        ins("output_stream", V(17)),
        ins("print_char", 100),
    ], {"data": bytes(20)}


def host(version):
    """Instructions the host answers: each result is a big-endian word of the inputs."""
    items = [
        ins("random", 6, store=16),
        ins("random", -5, store=17),
        ins("verify", to="a"),
        ins("store", 18, 1),
        label("a"),
        ins("save", **({"to": "b"} if version == 3 else {"store": 19})),
        label("b"),
        ins("restore", **({"to": "c"} if version == 3 else {"store": 20})),
        label("c"),
        ins("output_stream", 2),
        ins("output_stream", -2),
        ins("input_stream", 0),
    ]
    if version == 3:
        items += [ins("split_window", 1), ins("set_window", 0), ins("show_status")]
    if version >= 4:
        items += [ins("buffer_mode", 1), ins("set_text_style", 2), ins("erase_line", 1)]
    if version >= 5:
        items += [
            ins("save_undo", store=21),
            ins("piracy", to="d"),
            ins("store", 22, 1),
            label("d"),
            ins("set_colour", 2, 9),
            ins("sound_effect", 1),
        ]
    items += [ins("random", 300, store=23), ins("random", 7, store=24)]
    yield items, {"draws": (4, 0, 65535)}


def _words(version, words, separators=b",."):
    """A dictionary of lower case words, each with its place as data."""
    size = 6 if version == 3 else 9
    entries = b"".join(
        zchars([*(ord(c) - 91 for c in word[:size]), *[5] * (size - len(word))])
        + bytes([i + 1])
        for i, word in enumerate(words)
    )
    head = bytes([len(separators), *separators, size // 3 * 2 + 1])
    return head + len(words).to_bytes(2, "big") + entries


def lines(version):
    """Lines and keys from the host, and their division into words."""
    read = "sread" if version < 5 else "aread"
    result = {"store": 18} if version >= 5 else {}
    data = bytes([24, *bytes(39), 3, *bytes(23)])
    items = [
        ins("add", DATA, 40, store=16),
        ins(read, DATA, V(16), **result),
        ins("storeb", DATA, 1, 0),
        ins("push", V(16)),
        ins("push", DATA),
        ins(read, V(0), V(0), **result),
        ins("storeb", DATA, 1, 0),
        ins(read, DATA, V(16), **result),
    ]
    script = ("Take  box,lamp", "x2 %! boxes,,take.lamps", "")
    options = {"data": data, "words": _words(version, ["box", "lamp", "take"])}
    yield items, {**options, "lines": script}
    yield items, {**options, "lines": script[:1]}
    if version >= 4:
        keys = [ins("read_char", 1, store=17), ins("read_char", 1, store=18)]
        yield keys, {"keys": (65, 13)}
        yield keys, {"keys": (65,)}
    if version < 5:
        return
    yield [
        ins("add", DATA, 40, store=16),
        ins("add", DATA, 64, store=17),
        ins("aread", DATA, 0, store=18),
        ins("tokenise", DATA, V(16)),
        ins("tokenise", DATA, V(16), V(17), 1),
        ins("aread", DATA, V(16), store=18),
        ins("add", DATA, 80, store=19),
        ins("encode_text", DATA, 4, 3, V(19)),
        ins("add", DATA, 88, store=19),
        ins("encode_text", DATA, 12, 2, V(19)),
    ], {
        "data": data + _words(version, ["lamps", "zz"], b"!") + bytes(16),
        "words": _words(version, ["box", "lamp", "take"]),
        "alphabet": bytes(range(97, 123))
        + b"ABCDEFGHIJKLMNOPQRSTUVWXYb  0123456789.,!?_#'\"/\\-:()",
        "lines": ("a Bz%d lamps!zz", " lamp"),
    }


def screens(version):
    """Windows, the cursor, fonts and tables of text."""
    if version < 4:
        return
    yield [
        ins("split_window", 3),
        ins("set_window", 1),
        ins("set_cursor", 2, 70),
        ins("print", text=ztext("twelve chars\nmore")),
        ins("get_cursor", DATA),
        ins("set_window", 0),
        ins("add", DATA, 4, store=16),
        ins("get_cursor", V(16)),
        ins("set_cursor", 2, 2),
        ins("erase_window", 1),
        ins("erase_window", -1),
        ins("output_stream", -1),
        ins("print", text=ztext("hidden")),
        ins("output_stream", 1),
        ins("output_stream", 2),
        ins("print", text=ztext("shown")),
    ], {"data": bytes(8)}
    if version < 5:
        return
    yield [
        ins("print_table", DATA, 3, 2, 1),
        ins("print_table", DATA, 2),
        ins("print_table", DATA, 0, 3),
        ins("new_line"),
        ins("split_window", 4),
        ins("set_window", 1),
        ins("set_cursor", 2, 5),
        ins("print_table", DATA, 3, 2),
        ins("add", DATA, 8, store=16),
        ins("get_cursor", V(16)),
        ins("add", DATA, 12, store=17),
        ins("output_stream", 3, V(17)),
        ins("print_table", DATA, 2, 3, 2),
        ins("output_stream", -3),
        ins("set_font", 4, store=18),
        ins("set_font", 0, store=19),
        ins("set_font", 3, store=20),
        ins("check_unicode", 65, store=21),
        ins("check_unicode", 0xE4, store=22),
        ins("check_unicode", 0x3A9, store=23),
        ins("check_unicode", 7, store=24),
        ins("print_unicode", 0xE4),
    ], {"data": b"abcdefgh" + bytes(24)}


def states(version):
    """States that the host keeps and gives back."""
    yield [
        ins("storew", DATA, 0, 7),
        ins("loadb", 0x11, 0, store=16),
        ins("test", V(16), 1, to="again"),
        ins("output_stream", 2),
        ins("print", text=ztext("first ")),
        ins("restart"),
        label("again"),
        ins("print", text=ztext("second")),
    ], {"data": bytes(2)}
    if version < 5:
        return
    yield [
        ins("restore_undo", store=16),
        ins("save_undo", store=17),
        ins("je", V(17), 2, to="undone"),
        ins("store", 18, 5),
        ins("storew", DATA, 0, 9),
        ins("print", text=ztext("saved ")),
        ins("restore_undo", store=19),
        label("undone"),
        ins("print", text=ztext("undone")),
    ], {"data": bytes(2)}


CLASSES = (
    arithmetic,
    variables,
    calls,
    objects,
    properties,
    printing,
    tables,
    streams,
    host,
    lines,
    screens,
    states,
)
RUN = ("lines", "keys", "draws")


def _placed(items):
    """The main code, a jump over the routines and strings, and the stop after them."""
    cut = next(
        (i for i, item in enumerate(items) if item[0] in ("routine", "text")),
        len(items),
    )
    main = [item for item in items[:cut] if item[:2] != ("jump", (Ref("stop"),))]
    return [label("main"), *main, label("stop"), ins("quit"), *items[cut:]]


def cases(version):
    """Every case of a version, named by class and position."""
    for group in CLASSES:
        for number, (items, options) in enumerate(group(version)):
            build = {key: value for key, value in options.items() if key not in RUN}
            run = {key: value for key, value in options.items() if key in RUN}
            built = story(version, _placed(items), **build)
            yield Case(f"{group.__name__}-{number}-v{version}", built, **run)
