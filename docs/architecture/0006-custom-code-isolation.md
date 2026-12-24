# 0006 — Custom Python runs in a restricted subprocess

**Status:** accepted

Strategies and notebook cells are arbitrary Python written by the user. They run in a separate
process with four layers of restriction:

1. An AST allow-list rejects imports outside a short list, dunder access and dangerous builtins.
2. The interpreter starts in isolated mode with an empty environment and a temporary directory.
3. CPU time, wall time and output size are limited.
4. On macOS, `sandbox-exec` denies network access and writes outside the temporary directory.

This protects against mistakes and casual misuse. It is **not** a boundary against a determined
attacker: CPython cannot be sandboxed reliably from within. The API therefore binds to localhost,
validates the `Host` and `Origin` headers, and must not be exposed to a network.
