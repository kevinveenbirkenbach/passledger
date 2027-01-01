# Changelog

## [0.7.0] - 2027-01-01

Changed:

- Config: a rule field takes *:snake*, *:pascal* or no format
- Config: a glob that a match turns into a regular expression exits 2
- Select: *--plan* exits 2 when its way passes a link git stores
- Select: a test path that forces the direction of text exits 2
- Ledger: a path that passes a link git stores exits 2
- Ledger: so does a file git stores, under any spelling
- Ledger: a database with content but no passes table exits 2
- Lint: characters that turn or mark the direction are escaped
- Lint: so is the start of a workflow command, also in error messages
- CI: the *Quality* workflow is 1.11.0, OpenSSF Scorecard runs weekly

Fixed:

- Select: a moved link on a search path runs the tests that pass it
- Observe: a file read through a link counts when the link is gone later
- Observe: so does one read past a folder that a link replaces later
- Lint: a link to itself is treated alike on every Python version

Upgrade notes:

- *{stem:s}*, *{n:0>3}* and *{stem!s}* in a rule worked and exit 2 now
- A ledger behind a link git stores worked and exits 2 now
- A pass from 0.6.1 no longer counts; a proven base still skips tests

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): checks, links, workflow

## [0.6.1] - 2026-12-29

Changed:

- Select: more files count for a test, so a change can select more tests
- CI: the *Quality* workflow is v1.9.0

Fixed:

- Select: a *pythonpath* entry keeps its links and folders on the way
- Select: a folder of data that an import names counts beside a package too
- Select: a package named like a test, a conftest or a folder above it counts
- Select: modules named like a test count under *append*
- Select: the same under *consider_namespace_packages*
- Select: modules named from the root count under *importlib*
- Select: a folder above an imported module counts
- Select: ends when a Python root leads through another, as *lib/../src*
- Select: a null byte in *base* or *pythonpath* ends with exit 2
- Observe: links and patterns are read again after the run
- Observe: *--write* works where files have no owner

Upgrade notes:

- A pass from 0.6.0 no longer counts; a proven base still skips tests
- *append* on a command line alone is unseen: write it into a pytest file
- The same holds for *consider_namespace_packages*
- Delete folders with only a *__pycache__*, or the base proves fewer tests

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): selection, observe, workflow

## [0.6.0] - 2026-12-25

Changed:

- Lint: a *global* value that matches no file is a finding
- Lint: a *python-roots* entry that holds no file is a finding
- Record: a report that declares a document type is refused
- Select: some tests run once more, since the base proves less

Fixed:

- Select: an ignored *conftest.py* or package file counts as an input
- Select: namespace packages and modules that hide a standard one count
- Select: a linked test path and an absolute *pythonpath* entry count
- Select: a submodule or LFS file that is not checked out counts as absent
- Select: a base name that several refs carry is no base
- Select: 33 s instead of 58 s for the largest suite of *infinito-nexus/core*
- Lint: 3.6 s instead of 10.8 s for *infinito-nexus/core*
- Record: no pass beside a failed teardown, a skipped class or a warning
- Record: flaky and rerun failures count as failures
- Observe: reads in threads, in plugin fixtures and of certificates count
- Observe: *--write* keeps owner, group, mode and encoding of a file
- Observe: a reason names the program of a call, never its data
- Git: a nested repository is read from disk only
- Git: an error carries the reason git gave

Upgrade notes:

- Drop every *global* value that matches no file, or *lint* fails
- Name the base by its full ref, such as *refs/remotes/origin/main*
- A pass from 0.5.0 no longer counts; a proven base still skips tests
- Run *select --suite NAME --all* once for a full run after the update

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): selection, reports, speed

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
