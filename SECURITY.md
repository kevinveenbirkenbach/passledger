# Security Policy

passledger decides which tests a run leaves out. It trusts the checkout it
runs in, its configuration, its `base-proof` command and its tests included;
the [Trust](README.md#trust-) section of the README draws that line.

Whatever goes beyond that line is a security problem, such as a command that
runs something the repository stores and the README does not name, or that
writes to a place neither the command line nor the configuration names.

## Report a Vulnerability

Please do not open a public issue or pull request for a security problem.

Use the [private report form](https://github.com/kevinveenbirkenbach/passledger/security/advisories/new)
of GitHub. Only the maintainer reads it.

A report that helps includes:

- a short description of the problem
- the version, from `pip show passledger` or the commit you run
- the `[tool.passledger]` table and the smallest repository that shows it
- what happens, and what should happen instead

Fixes go into the next release. Please check the problem on the newest one
before you report it.

For help and everything else, open a public issue in this repository.
