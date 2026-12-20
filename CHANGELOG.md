# Changelog

## [0.5.0] - 2026-12-20

Added:

- Observe: *passledger.observe.spike* replays recent commits per proposal set

Fixed:

- Lint, select: a glob reads only the paths its literal prefix can match

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): glob prefix scan, spike replay

## [0.4.0] - 2026-12-18

Added:

- Observe: a file search can announce its globs through *sys.audit*
- Observe: an announced glob is proposed and checked as a *covers:* value

Fixed:

- Observe: a glob matching no file widens to the nearest tree with one

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): observe glob scopes

## [0.3.1] - 2026-12-18

Fixed:

- Observe: a read through a link outside the repository is recorded
- Observe: an outside link into a repository link keeps that link as input

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): observe outside links

## [0.3.0] - 2026-12-17

Added:

- Lint: a *covers:* line naming only the test itself fails
- Config: *self-exempt* lets a marked test keep a self-only *covers:* line
- Observe: a test reading only its imports is proposed the modules it imports

Fixed:

- Lint: globs, *re:* values and linked tests count for the self-only check
- Lint: a UTF-16 or UTF-32 test is read for its *self-exempt* marker
- Observe: an import through a link proposes the file the link reaches

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): covers lint, observe imports

## [0.2.0] - 2026-12-15

Added:

- Observe: *observe* records what each test file reads and proposes *covers:*
- Observe: *observe --check* fails when a test reads outside its inputs
- Lint: *require-covers* asks every suite test for a mirror, rule or *covers:*
- Covers: a directive may end with *reason:* and why it is that wide

Changed:

- Select: links, generated sources, environment and pytest config are inputs

Fixed:

- Select: each file is parsed once and its imports resolve once per run
- Covers: *data/\*\** also matches the entry *data*, so a swapped link counts

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): observe, covers lint, select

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
