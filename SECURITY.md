# Security

## Reporting a vulnerability

Do not open a public issue. Use *Security → Report a vulnerability* in the GitHub repository, with the steps
to repeat it. Only the latest version receives corrections.

## What the application protects against

| Risk | Measure |
| --- | --- |
| Access from the network | Listens on `127.0.0.1` by default and warns if that is changed |
| A web page that sends requests to the local server | `Origin` and `Sec-Fetch-Site` are checked in every request that changes something |
| DNS rebinding | Only known host names are accepted |
| Code injected in the interface or in a report | React and Jinja escape text, and a content security policy blocks external scripts |
| Formulas in exported spreadsheets | Text that starts like a formula is neutralised |
| Large or malformed files | Size limit, and strict parsing |
| Mistakes in custom Python | Separate process, allowed imports only, time limits, and on macOS no network or writing outside a temporary folder |

## What it does not protect against

- **Malicious Python code.** The isolation prevents accidents. It is not a barrier against someone who wants
  to break it. There is no memory limit, and on Linux the operating system does not block the network. Do not
  paste strategies or notebooks from people you do not trust.
- **Other users of the same computer.** There are no accounts, and data is not encrypted.
- **Exposure to the internet.** Do not do it. There is no authentication.

## Known vulnerabilities in dependencies

| Identifier | Package | Why it is accepted for now |
| --- | --- | --- |
| [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) | Pillow 13.0.0, through Matplotlib | A crafted TIFF image can crash a program that divides images with `ImageMath`. The platform does not open images or use that function. There is no corrected version on 24 December 2026 |

The workflow checks every other dependency and fails if a new vulnerability appears.

The application does not use credentials, does not send telemetry and only connects to a data source when the
user asks for a download.
