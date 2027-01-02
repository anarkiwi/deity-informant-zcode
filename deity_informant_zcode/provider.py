"""Verified story-file memory for Deity Informant's zero-call snapshot scope."""

from dataclasses import dataclass
from hashlib import sha256
import re

import deity_informant_ir as di
from llvm_irbridge import ir


@dataclass(frozen=True, slots=True)
class StoryImage:
    """Logical story bytes and the optional digest of the verified source file."""

    data: bytes
    sha256: str | None

    def _word(self, at: int) -> int:
        return int.from_bytes(self.data[at : at + 2], "big")

    @property
    def layout(self) -> dict[str, int]:
        """Header fields locating objects, globals and the memory regions."""
        return {
            "version": self.data[0],
            "objects": self._word(10),
            "globals_base": self._word(12),
            "dynamic_end": self._word(14),
            "limit": min(len(self.data), 65536),
        }

    @property
    def initial_pc(self) -> int:
        """V6 starts after the local count in the packed main routine."""
        pc = self._word(6)
        return 4 * pc + 8 * self._word(40) + 1 if self.data[0] == 6 else pc


def _bytes(module: ir.Op) -> bytes:
    value = module.prop("z.bytes") or ""
    shape = re.fullmatch(r'dense<("0x[0-9a-fA-F]+"|\[.*\])> : tensor<(\d+)xi8>', value)
    if not shape:
        raise ValueError("expected z.bytes as a dense byte vector")
    body, length = shape.groups()
    if body.startswith('"'):
        data = bytes.fromhex(body[3:-1])
    else:
        elements = module.ints("z.bytes")
        if any(not -128 <= n <= 255 for n in elements):
            raise ValueError("invalid byte in z.bytes")
        data = bytes(n & 255 for n in elements)
    if len(data) != int(length) or len(data) < 64:
        raise ValueError("invalid z.bytes length")
    return data


def story_image(module: ir.Op, image: bytes | None = None) -> StoryImage:
    """Validate the embedded header. Supplied bytes must match both digest and embedded data."""
    data = _bytes(module)
    digest = None
    if image is not None:
        digest = sha256(image).hexdigest()
        if digest != module.prop("z.sha256") or not image.startswith(data):
            raise ValueError("story file does not match z.sha256 and z.bytes")
    story = StoryImage(data, digest)
    layout = story.layout
    version = layout["version"]
    if version not in range(3, 9) or not 64 <= layout["dynamic_end"] <= layout["limit"]:
        raise ValueError("invalid story layout")
    unit = 2 if version == 3 else 4 if version <= 5 else 8
    size = int.from_bytes(data[26:28], "big") * unit
    if not size:
        size = len(image) if image is not None else len(data)
    if size != len(data):
        raise ValueError("story header length disagrees with z.bytes")
    for field, key in (
        ("version", "version"),
        ("dynamic_end", "dynamic_end"),
        ("static_end", "limit"),
    ):
        attr = "z." + field
        if module.prop(attr) is None or module.int_prop(attr) != layout[key]:
            raise ValueError(f"{attr} disagrees with story header")
    return story


def _state(story: StoryImage, label: str) -> di.MemoryState:
    if story.sha256 is None:
        raise ValueError("memory state requires the original file")
    if not label:
        raise ValueError("empty memory label")
    at = story.layout["dynamic_end"]
    length = len(story.data) - at
    readonly = (di.Span(di.Address("story", at), length),) if length else ()
    cells = tuple(
        di.Cell(di.Address("story", i), value) for i, value in enumerate(story.data)
    )
    return di.MemoryState(label, readonly, cells)


def story_memory(
    module: ir.Op, image: bytes, *, label: str = "initial"
) -> di.MemoryState:
    """File contents before interpreter startup, excluding file padding."""
    return _state(story_image(module, image), label)


def story_snapshot(
    module: ir.Op, image: bytes, *, label: str = "initial"
) -> di.Snapshot:
    """A memory-only snapshot with no instructions, path evidence or execution claims."""
    story = story_image(module, image)
    if story.sha256 is None or not 64 <= story.initial_pc < len(story.data):
        raise ValueError("snapshot needs a verified story and valid initial PC")
    state = _state(story, label)
    revision = sha256(
        b"zcode-file-memory-v1\0" + story.sha256.encode("ascii")
    ).hexdigest()
    scope = di.Scope(
        cpu=f"zcode-v{story.data[0]}",
        image=story.sha256,
        states=(di.State(label, story.sha256),),
        entries=(di.Entry(di.Address("story", story.initial_pc), ()),),
        volatile=(),
        sensitive=(),
        mapping="story",
        devices="none",
        driver="file-image",
        interrupts="none",
        horizon=di.Finite((0,)),
    )
    return di.Snapshot(
        version=di.VERSION,
        scope=scope,
        graph=di.Graph(revision, (), ()),
        memory=di.MemoryInput(revision, (state,), (), (), (), ()),
        evidence=(),
        results=(),
        correspondence=(),
    )
