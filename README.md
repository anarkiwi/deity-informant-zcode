# Deity Informant Z-code

A Python 3.12+ instruction provider for the [Z-machine, versions 3, 4, 5, 7 and 8](docs/provider.md).
It emits instructions and ordered access sites in
[Deity Informant IR](https://github.com/anarkiwi/deity-informant-ir), and exports the
[physical layout](docs/layout.md) of a story.

```sh
pip install -e '.[dev]'
pytest -n auto --dist=worksteal --cov=deity_informant_zcode --cov-fail-under=86
```

```python
from deity_informant_ir import Address, Site
from deity_informant_zcode import Z5

site = Site(Address("m", 0x1000), "flat", 0)
instruction = Z5.effects(site, bytes.fromhex("8c 00 12"))  # jump
assert instruction.operations[-1].aux == 0x1013
```

[Main Deity Informant](https://github.com/anarkiwi/deity-informant/blob/main/docs/instruction-programs.md)
lifts these effects to a graph, MLIR and C. The [provider guide](docs/provider.md) covers the
projection, the host ports, unsupported instructions, the component boundary and the tests.
Install the `reference` extra for replay on the dezorkify virtual machine and the `layout` extra
for layout export.
