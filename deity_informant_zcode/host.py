"""The host of a story: its screen, streams, random draws, input and saved states.

An instruction writes a request to the port of its number, a count and that many big-endian
words, and reads any answer from the same port. Characters go to the text ports as two bytes.
An instruction that waits stops the run at address 0 with its own address in the PC register,
and ``Host.resume`` gives the state and the answers that the story goes on with.
"""

from collections import deque
from copy import deepcopy
import struct

from ._decode import CLASSES
from ._ir import DEFAULT, PC, TABLE_PORT, TEXT_PORT
from ._opcodes import DECODE

LEVELS = 16
_UNKNOWN = "\ufffd"
_CURRENT = -3
_LINES = ("sread", "aread")
WAITS = frozenset((*_LINES, "read_char", "save", "restore", "save_undo"))
WAITS |= {"restore_undo", "restart", "quit"}


def unicode(story):
    """The characters of ZSCII 155 and up: the story's Unicode table or the standard one."""
    extension = int.from_bytes(story[0x36:0x38], "big") if story[0] >= 5 else 0
    words = int.from_bytes(story[extension : extension + 2], "big") if extension else 0
    table = (
        int.from_bytes(story[extension + 6 : extension + 8], "big") if words >= 3 else 0
    )
    if not table:
        return DEFAULT
    codes = struct.unpack_from(f">{story[table]}H", story, table + 1)
    return "".join(map(chr, codes))


def _signed(word):
    return (word ^ 0x8000) - 0x8000


class Screen:
    """The selected window and each window's cursor, height, width and font."""

    def __init__(self, rows, columns):
        self.rows = rows
        self.shown = True
        self.window = 0
        self.cursor = [[1, 1], [1, 1]]
        self.size = [[rows, columns], [0, columns]]
        self.font = [1, 1]
        self.corner = (1, 1)

    def find(self, number):
        """A window's number, or ``None`` if there is no such window."""
        number = self.window if _signed(number) == _CURRENT else number
        return number if number < 2 else None

    def split(self, height):
        """Give the upper window a height."""
        self.size[1][0] = min(height, self.rows)
        if any(at > most for at, most in zip(self.cursor[1], self.size[1])):
            self.cursor[1] = [1, 1]

    def erase(self, number):
        """Erase a window, or all of them and join them for -1."""
        if _signed(number) == -1:
            self.window = 0
            self.cursor = [[1, 1], [1, 1]]
            self.split(0)
        elif _signed(number) != -2 and self.find(number) is not None:
            self.cursor[self.find(number)] = [1, 1]

    def move(self, row, column=0, window=0xFFFD):
        """Move the cursor of the upper window while it is selected."""
        if _signed(row) >= 0 and self.window == 1 and self.find(window) is not None:
            self.cursor[self.find(window)] = [max(row, 1), max(column, 1)]

    def place(self):
        """The row and column that a story reads as its cursor."""
        return tuple(self.cursor[1]) if self.window else (self.rows, 1)

    def show(self, text):
        """Move the upper window's cursor over text. The result is whether the lower window
        shows it."""
        if not self.shown or not self.window:
            return self.shown
        cursor, (height, width) = self.cursor[1], self.size[1]
        for char in text:
            if char == "\n":
                cursor[:] = min(cursor[0] + 1, max(height, 1)), 1
            elif cursor[1] <= width:
                cursor[1] += 1
        return False


class Host:  # pylint: disable=too-many-instance-attributes
    """Answers the ports of one story with scripted lines, keys and random draws."""

    def __init__(self, story, *, lines=(), keys=(), draws=(), rows=24, columns=80):
        self.names = {
            number + CLASSES[kind]: name
            for (version, kind, number), (name, _) in DECODE.items()
            if version == story[0]
        }
        self.extra = unicode(story)
        self.lines, self.keys, self.draws = iter(lines), iter(keys), iter(draws)
        self.screen = Screen(rows, columns)
        self.answers = deque()
        self.request = []
        self.text = []
        self.waits = None
        self.saved = deque(maxlen=LEVELS)
        self.fed = 0

    def __call__(self, _address, ports):
        """The next byte of an answer after the port accesses of a reference run, or ``None``
        if the host has none."""
        self.feed(ports)
        return self.read()

    def feed(self, ports):
        """Take the writes among the port accesses of a run that are new."""
        for kind, port, value in ports[self.fed :]:
            if kind == "out":
                self.write(port, value)
        self.fed = len(ports)

    def read(self):
        """The next byte of an answer, or ``None``."""
        return self.answers.popleft() if self.answers else None

    def write(self, port, value):
        """Take a byte that an instruction writes to a port."""
        self.request.append(value)
        if port in (TEXT_PORT, TABLE_PORT):
            if len(self.request) == 2:
                if port == TEXT_PORT:
                    self.show(self.char(self.request[0] << 8 | self.request[1]))
                self.request.clear()
        elif len(self.request) == 1 + 2 * self.request[0]:
            words = struct.unpack(f">{self.request[0]}H", bytes(self.request[1:]))
            self.request.clear()
            name = self.names[port]
            if name in WAITS:
                self.waits = name
            else:
                getattr(self, f"_{name}", lambda _: None)(words)

    def char(self, code):
        """The character that a ZSCII code prints."""
        if code in (0, 13):
            return "\n" * (code == 13)
        if 32 <= code <= 126:
            return chr(code)
        return (
            self.extra[code - 155 : code - 154] if 155 <= code <= 251 else ""
        ) or _UNKNOWN

    def zscii(self, char):
        """The ZSCII code of a character of input."""
        if " " <= char <= "~":
            return ord(char.lower())
        low = char.lower()
        at = self.extra.find(low if len(low) == 1 else char)
        return 155 + at if 0 <= at <= 251 - 155 else ord("?")

    def show(self, text):
        """Print text in the selected window."""
        if self.screen.show(text):
            self.text.append(text)

    def answer(self, *words):
        """Give words to the instruction that asked."""
        self.answers.extend(struct.pack(f">{len(words)}H", *words))

    def _random(self, words):
        most = words[0]
        draw = next(self.draws, None) if _signed(most) > 0 else most + 1
        if draw is not None:
            self.answer(((draw - 1) % 0x10000 % most + 1) * (_signed(most) > 0))

    def _verify(self, _words):
        self.answer(1)

    def _split_window(self, words):
        self.screen.split(words[0])

    def _set_window(self, words):
        if words[0] < 2:
            self.screen.window = words[0]
            self.screen.cursor[1] = [1, 1]

    def _erase_window(self, words):
        self.screen.erase(words[0])

    def _set_cursor(self, words):
        self.screen.move(*words[:3])

    def _get_cursor(self, _words):
        self.answer(*self.screen.place())

    def _set_font(self, words):
        window, old = self.screen.find(*words[1:2] or [_CURRENT % 0x10000]), 0
        if window is not None and words[0] in (0, 1, 4):
            old = self.screen.font[window]
            self.screen.font[window] = words[0] or old
        self.answer(old)

    def _output_stream(self, words):
        if abs(_signed(words[0])) == 1:
            self.screen.shown = _signed(words[0]) > 0

    def _print_table(self, words):
        row, corner = words[0], self.screen.corner
        if not row:
            self.screen.corner = self.screen.place()
        elif self.screen.window:
            self.screen.move(min(corner[0] + row, 0xFFFF), corner[1], 1)
        else:
            self.show("\n")

    def _print_unicode(self, words):
        self.show(chr(words[0]))

    def _check_unicode(self, words):
        char = chr(words[0])
        typed = " " <= char <= "~" or (not char.isascii() and char in self.extra)
        self.answer(int(char.isprintable() or typed) | typed << 1)

    def resume(self, memory, registers, start):
        """The memory, registers and address that the story goes on with after a run stopped
        for the host, and the instruction that waited. ``start`` is such a state for a story
        that starts again. The result is ``None`` where the story or its script is over.
        """
        waits = self.waits
        state = memory, registers, struct.unpack_from("<I", registers, PC.offset)[0]
        if waits in _LINES:
            line = next(self.lines, None)
            if line is None:
                return None
            self.answers.extend([len(line), *map(self.zscii, line), 13])
        elif waits == "read_char":
            key = next(self.keys, None)
            if key is None:
                return None
            self.answer(key)
        elif waits == "save_undo":
            self.saved.append((state, deepcopy(self.screen)))
            self.answer(1)
        elif waits == "restore_undo" and self.saved:
            (kept, registers, at), self.screen = self.saved.pop()
            state = _flags(kept, memory), registers, at
            self.answer(2)
        elif waits == "restart":
            state = _flags(start[0], memory), *start[1:]
            self.screen.shown = True
            self.screen.erase(0xFFFF)
        elif waits in ("save", "restore", "restore_undo"):
            self.answer(0)
        else:
            return None
        return *state, waits


def _flags(memory, now):
    """Memory with the two low bits of Flags 2 as they are now."""
    memory = bytearray(memory)
    memory[0x11] = memory[0x11] & ~3 | now[0x11] & 3
    return bytes(memory)
