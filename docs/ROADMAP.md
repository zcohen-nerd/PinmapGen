# Roadmap

*Last updated with the 0.6.0 corrective pass (December 2026). This page
states intent; it is not a schedule and nothing here is a commitment to a
date.*

## Where this is going

PinmapGen 1.0 is intended to be published through the Autodesk Fusion App
Store (the Autodesk Design and Make Marketplace), so that it can be
installed from inside Fusion instead of by copying script files.

Two things about that goal are **not yet established**:

- What the Marketplace requires of a submission — packaging, installer
  format, review criteria, licensing terms — has not been researched for
  this project. The milestones below assume there are such requirements;
  they do not claim to know them.
- Publication is Autodesk's decision. A 1.0.0 that meets every milestone
  here is still subject to Autodesk's review and approval.

## Milestones

| Version | Theme | What it is for |
|---------|-------|----------------|
| **0.6.0** | Data integrity and reliability | Every run either writes a pin map that faithfully represents the schematic export, or fails visibly and writes nothing. |
| **0.7.0** | Hardware profiles and firmware correctness | The pin data itself: per-package and per-board definitions, verified Arduino pin numbering for more than one reference board per chip, capability data checked against manufacturers' documents. |
| **0.8.0** | Marketplace-compatible Fusion integration and packaging | The Fusion side in a form the Marketplace can accept, and an installable package. Starts with establishing what the Marketplace actually requires. |
| **0.9.0** | Product polish, installation qualification and submission preparation | First-run experience, documentation, installation tested on clean machines, the submission materials. |
| **1.0 RC** | Independent verification and release qualification | A release candidate verified by someone other than its authors, on real hardware and real Fusion projects. |
| **1.0.0** | Marketplace submission and public release | Submitted to Autodesk; public release subject to Autodesk's approval. |

## What is deliberately not in 0.6.0

These came up while 0.6.0 was being corrected and are left for the
milestone they belong to:

- **Board-specific pin numbering** (0.7.0). The Arduino header uses one
  reference board per chip (Uno, Mega 2560, Zero) and is not generated at
  all for nRF52840 and ATSAMD51. Board labels such as `D13` are refused
  rather than mapped. A board-profile mechanism would lift both
  restrictions.
- **Per-package profiles** (0.7.0). One RP2350 profile serves both
  packages; the STM32G0 profile was checked against the STM32G071 only.
- **Pins that are GPIOs only in some designs** (0.7.0). QSPI pins of the
  RP2040/RP2350, USB pins of the RP2350 and `VDD_SPI`/GPIO11 of the
  ESP32-C3 are reported when connected but cannot be mapped.
- **Marketplace integration, installers, licensing changes, a new Fusion
  add-in** (0.8.0 and later). 0.6.0 keeps the existing ULP scripts.

## How a milestone is closed

Each release has a folder under [`docs/releases/`](releases/) with what was
done, how it was verified, what was not verified, and a checklist of the
tests only the owner can run (inside Fusion, on hardware). A release is
accepted by the owner, not by its test suite.
