# Test fixtures for the 0.6.0 data-integrity regression tests

Every file in this directory is **synthetic**: written by hand to exercise
one behaviour. None of them is an export from Autodesk Fusion, EAGLE or any
other ECAD tool, and none describes a real board.

| File | What it models | Used for |
|------|----------------|----------|
| `rp2040_full_symbol.csv` | A netlist that lists *every* pin of an RP2040 symbol (supply, ground pad, crystal, SWD, USB, QSPI) next to its GPIOs, with the package pad in a `Pad` column. Pin names follow the RP2040 datasheet and Raspberry Pi's reference-design symbol. | Non-GPIO pin accounting (PMG-009), pad/pin separation (PMG-002) |
| `eagle_entity_expansion.sch` | EAGLE-shaped XML whose DOCTYPE declares nested internal entities (a bounded "entity expansion" document). | Unsafe-XML refusal (PMG-039) |
| `eagle_mcu_inside_module.sch` | EAGLE-shaped XML where the MCU part `U1` exists only inside a module. | Hierarchy diagnostic (PMG-040) |
| `eagle_module_with_top_level_mcu.sch` | EAGLE-shaped XML with a module, where the MCU is on a top-level sheet. | Hierarchy notice (PMG-040) |

The first three were first written for the independent audit of 0.5.2 and
are reused here unchanged. Tests that need other inputs build them inline
in a temporary directory.
