# Security Policy

## Supported versions

PinmapGen is pre-1.0. Security fixes are made on the latest released
minor version only.

| Version | Supported |
|---------|-----------|
| latest 0.x release | yes |
| older releases | no — please upgrade |

## What counts as a security issue

PinmapGen reads files that may come from someone else (netlist CSVs, EAGLE
schematics, MCU profile TOML files) and writes source code that is then
compiled or imported. Please report, for example:

- an input file that makes PinmapGen execute code, read or write files
  outside the output directory, or consume unbounded memory or time;
- an input (net name, pin name, reference designator, file name) that
  makes a **generated** file contain code the user did not ask for;
- a way to make PinmapGen report success while writing a pin map that does
  not match its input (a data-integrity failure — this tool's output ends
  up driving hardware);
- a weakness in the release workflow or in the published artifacts.

Ordinary bugs (a wrong diagnostic, a crash with a clear error message, a
missing MCU pin) belong in the public issue tracker.

## Reporting a vulnerability

Please **do not** describe the details in a public issue.

1. Use GitHub's private vulnerability reporting for this repository:
   **Security → Report a vulnerability** on the repository page. This
   opens a report only the maintainers can see.
2. If that button is not available, open a public issue that says only
   that you have a security report and ask for a private channel — no
   details — and a maintainer will follow up.

No e-mail address is listed here on purpose: none has been designated for
security reports.

Include the PinmapGen version (`python -m tools.pinmapgen.cli --version`),
your Python version and OS, the smallest input that shows the problem, and
what you observed.

## What to expect

This project is maintained by one person without a service-level
commitment. You will get an acknowledgement when the report is read, and
you will be credited in the changelog unless you ask not to be. Please
allow a reasonable time for a fix before disclosing publicly.

## Scope notes

- The Fusion ULPs run PowerShell and the PinmapGen CLI on your machine
  with your privileges. Only run ULPs from a source you trust.
- A custom profile directory (`--profile-dir`) is data, not code, but it
  decides which pin names are accepted; treat third-party profiles as you
  would third-party configuration.
