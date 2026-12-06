# PinmapGen documentation

Start with the repository [README](../README.md) for installation and the
guided Fusion 360 workflow, or the [USER_GUIDE](../USER_GUIDE.md) for a
role-based tour (designer / firmware / instructor). The guides here go
deeper on one topic each:

| Guide | What it covers |
|-------|----------------|
| [usage.md](usage.md) | Full CLI reference: every option, per-MCU examples, watch mode, CI recipes |
| [workflows.md](workflows.md) | Team workflows: solo, designer+firmware pairs, classrooms, version control |
| [troubleshooting.md](troubleshooting.md) | Symptom → fix, including the exact validation messages the tool prints |
| [faq.md](faq.md) | Short answers: supported MCUs, licensing, when to regenerate |
| [diagnostics.md](diagnostics.md) | Exit codes, severities, every diagnostic code, the status line, how output is written and what a failed run leaves behind |
| [output-formats.md](output-formats.md) | What each generated file contains and how to consume it |
| [pinmap.schema.json](pinmap.schema.json) | JSON Schema for `pinmap.json` (schema version 1.x) |
| [extending.md](extending.md) | Adding a new MCU as a TOML profile — no code required |
| [FUSION_TEST_GUIDE.md](FUSION_TEST_GUIDE.md) | Manual test plan for the ULPs inside Fusion — the one part CI can't run |
| [ROADMAP.md](ROADMAP.md) | Planned milestones from 0.6.0 to a 1.0 published through the Autodesk Fusion App Store |

Fusion 360 specifics (installing and running the ULPs) live next to the
scripts themselves in
[fusion_addin/ULP_GUIDE.md](../fusion_addin/ULP_GUIDE.md).
