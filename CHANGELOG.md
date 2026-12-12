# Changelog

## [0.1.2] - 2026-12-12

Changed:

- Python: a child process's *PYTHONPATH* is a named limit, not a trigger

Fixed:

- Python: a local name like *meta_path* no longer makes a test always run
- Python: iterating *__path__* or *pkgutil.iter_modules* stays selectable

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): import-path narrowing

## [0.1.1] - 2026-12-12

First release of passledger: run only the test files whose inputs changed
since they last passed, in any language and with any JUnit-writing runner.

Added:

- CLI: *select* prints the test files to run, *record* reads JUnit reports
- CLI: *lint* checks covers values, *prune* and *durations* tend the ledger
- Fingerprint: SHA-256 over git blob ids of a test and everything it uses
- Fingerprint: mirror rules, *covers:* lines, *global* files and *salt-env*
- Python: static import closure, conftests, pytest_plugins, compiled modules
- Python: tests that may change *sys.path* or load unparsed code always run
- Ledger: a pass is keyed by suite; a failure revokes it and is remembered
- Ledger: an in-repository ledger must be git-ignored with its side files
- Base: a test unchanged since a green *base* commit skips via *base-proof*
- Reports: a failure no planned file owns fails every planned file
- Git: hook variables such as *GIT_INDEX_FILE* never reach passledger's git
- README: usage, trust model and every known limit of the fingerprint

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): passledger
