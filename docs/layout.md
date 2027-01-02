# Physical layout

The `layout` extra uses dezorkify's Python package. No story runs.

```sh
python -m pip install '.[layout]'
python -m deity_informant_zcode.layout_ir story.z5 layout.json
python -m deity_informant_zcode.survey stories layout.csv --layout-dir layouts --jobs 4
```

`deity_informant_zcode.layout_ir.convert(image)` takes story bytes. Read the resulting file with `deity_informant_ir.layout.decode`. Each function retains its discovery basis, address, defaults and blocks. The initial code can lack a routine header. Operands name zero-based local or global locations, the evaluation stack, or unsigned constants. A variable number passed by reference remains an operand of a variable access operation. Instructions retain their sizes, encoding forms, operand widths, branch senses and destinations, inline text and direct callees. For inline strings the `phrases` attribute lists the count of ordinary characters since the preceding substitution followed by `a` and an abbreviation index or `z` and an escaped character code. An empty string means no substitutions. Widths count bits.

When the sweep misses the target of a direct call from a named routine, the provider checks for a possible routine header in unexplained or inferred text spans. It follows these references through the decoder without a sweep and marks new functions `referenced`. A direct target can displace a stranded candidate. Any uncovered bytes from the old interpretation become `displaced_candidate` issues. Overlaps with stronger code, invalid direct targets and partially covered named candidates remain `competing_code` issues.

Object properties supply further evidence for indirect calls. A property can point to a zero-terminated table of length-prefixed words. If the table includes a known routine and every value is a possible packed routine address, the provider follows those references. For single-word properties the provider also checks the decoded control flow, local references, byte ownership and transitive calls. Only closed, disjoint candidates become `property` routines. This basis describes a static interpretation, without proving that the story ever calls it. The decoder's original conflict records remain available alongside the revised unexplained intervals.

The initial data segments exclude the union of instruction and header extents, including candidate routines. The provider records unresolved control flow, decode errors, conflicts, overlaps, stranded regions and unexplained bytes as issues. A successful validation checks the byte partition against the supplied disassembly. Discovery of additional code can change that partition. Pin a decoder version for comparable surveys.

## Assembly

`deity_informant_zcode.assemble(version, record)` encodes a dezorkify disassembly record and `encode(version, op)` a layout operation at its assigned address. Both preserve the recorded size and form. `deity_informant_zcode.choices` gives the `phrases` of packed text. `deity_informant_zcode.corpus` assembles synthetic stories from symbolic instructions for replay.
