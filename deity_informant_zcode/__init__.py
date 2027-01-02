"""Z-machine instruction effects and story layouts over the Deity Informant IR.

This package decodes Z-machine instructions to IR effects and exports the physical layout of a
story. It does not discover programs, lower them to MLIR or emit C: main Deity Informant lifts
the effects, and dezorkify owns the story format, the disassembly and the reference machine.
"""

from . import layout_ir
from .assembly import assemble, encode
from .literal import choices
from .provider import Z3, Z4, Z5, Z7, Z8, ZMachine

__all__ = [
    "Z3",
    "Z4",
    "Z5",
    "Z7",
    "Z8",
    "ZMachine",
    "assemble",
    "choices",
    "encode",
    "layout_ir",
]
