# passledger 🧾

Run only the test files whose inputs changed since they last passed, in any language.

Apart from `observe`, which records what tests read, passledger never runs a test. It tells your runner which test files to run, and afterwards it reads the runner's JUnit report and remembers which of them passed, keyed by a fingerprint of everything the test depends on. A test whose fingerprint already passed is skipped; a test that failed has no record and runs again. In CI you select everything. passledger needs Python 3.11 or later and git 2.43 or later on the PATH.

## How a test file is fingerprinted 🔑

The fingerprint is a SHA-256 over the git modes and blob ids of:

- the test file itself;
- its **mirrored sources**, from the mirror rules of the configuration;
- every file its **`covers:` directives** match, or, when it declares none, every file the inputs of the first matching **default rule** match;
- for a Python test, a test file whose name ends in `.py`, every **`conftest.py`** above it and every other one git stores, as pytest loads those of every collected directory into one session whose hooks reach every test it runs, and the **static import closure** of the test and those inside the repository, with the `__init__.py` and every compiled `__init__` of every package on the way, the test's and each conftest's own included, every direct submodule of a package it star-imports and every module `pytest_plugins` names, a string split on commas as pytest does, a module or package counting with its source, its package and every extension module (`.so`, `.pyd`) or `.pyc` git stores for it, beside it under its name, in its `__pycache__` or as the package's `__init__`, through linked directories too, and a star import taking compiled submodules as well; every compiled module git stores is moreover an input of every Python test, since Python may load one in place of any source, the test's and the conftests' own included, and a test whose closure imports one, or whose own or a conftest's own compiled form git stores, always runs, since passledger never parses a binary and cannot see what it imports; a module found neither as source, package nor binary counts with the file of its name beside it that an import hook loads or an extension module built in place comes from, a `.pyx`, `.pyw`, `.ipynb`, `.hy`, `.c` or `.cpp` file, and a test whose closure holds one always runs, while other files of its name, such as a `pytest.ini` beside `import pytest`, never count, and other import-hook languages are outside: list their sources in `covers:`; a module file on disk that git does not store, a `.py`, a `.pyc` or a `.so` or `.pyd` of any interpreter tag, of an imported module, of a package `__init__` on the way, of a module a star import takes or of the file itself, such as an ignored extension module built in place or a generated source, makes a test whose closure reaches it always run, even beside a source git stores, so a generated module git ignores, such as the `_version.py` of setuptools-scm or hatch-vcs that a package imports, makes every test reaching that package always run, and every Python test when a conftest reaches it: commit such a module or import it outside the test closure; a tracked link that reaches a file git does not store, such as `pkg/mod.py` linking to `../build/mod.py` with `build/` ignored, as a module, a package `__init__.py`, a `conftest.py` or the test itself, counts by its link text alone: its target is no input and does not make the test always run, so an edit of the target selects nothing; commit the target or link to a file git stores; absolute imports resolve from the `python-roots` and, as pytest's default import mode does, from the nearest directory without an `__init__.py` or whose name is no Python identifier of the importing file, of every `conftest.py` above it and of every one git stores, as pytest imports those into the session, and from every directory on the way whose `__init__.py` is a link reaching no repository file, and every file of the closure, the conftests' own included, also from those of the test, since the test run put them on `sys.path`; a test whose closure holds a file passledger's Python cannot parse, or that names `pytest_plugins` anywhere but in plain assignments of a literal, such as in an import, a loop target or a `globals()` key, spelled with escapes or compatibility characters too, or names `__getattr__` other than as a method of a class, or may change where Python imports from, naming `sys.path`, `meta_path`, `path_hooks`, `path_importer_cache`, `addsitedir` or pytest's `syspath_prepend` or `syspathinsert` in an attribute, an import, a keyword or a string constant, though not as the name of a variable, argument, function or class, using a package's `__path__` other than by iterating it or passing it to `pkgutil.iter_modules`, which takes `pkgutil` bound to that module and never imports what it lists, while `pkgutil.walk_packages` imports every subpackage and so counts, as does `__path__` named as a function, class, argument or global, reaching `path` or `__dict__` of `sys` or `site`, also as an attribute of another module such as `os.sys`, passing either to any call, such as `monkeypatch.setattr(sys, "path", ...)`, importing from either or importing either from another module or under another name, always runs, while `sys` bound to another name at run time is outside; a file passledger cannot read counts as unparsed too, and so does a submodule an import reaches into, which counts by its commit, since passledger never reads the code of a submodule, and in a repository whose root holds an `__init__.py` every file whose chain of packages reaches the root counts as unparsed, since pytest then imports it from above the root; imports and names built at run time, such as `importlib` calls or `setattr` with a computed name, are outside the static closure, and so is every child process a test starts, its `PYTHONPATH` included, and so are plugins pytest loads from its configuration or environment, through `-p` in `addopts`, `PYTEST_PLUGINS` or installed entry points, and so are modules Python runs at startup, such as a `sitecustomize.py`, `usercustomize.py` or `.pth` file in a directory on `sys.path`, `PYTHONPATH` included: list such files and the pytest configuration file in `global` and the variable in `salt-env`;
- the **global inputs** of the configuration, and the `pyproject.toml` it comes from, since `select` takes the working tree's configuration for the base fingerprint too, so a change to it never counts as proven by the base;
- the values of the configured **salt environment variables**, the **suite**, and the passledger version.

Blob ids come from git: the index for unchanged files, `git hash-object` for modified and untracked ones and for every file flagged skip-worktree or assume-unchanged, while an untracked file in a `__pycache__` directory, the cache Python writes on import and checks against its source, is no input at all; the executable bit counts even under `core.filemode=false`, and a tracked path that is no longer a file or a link counts as deleted. An id is git's blob after its `.gitattributes` and `core.autocrlf` conversions, so a change git does not see, such as line endings under `text=auto`, selects nothing; give worktrees that share a ledger the same conversion settings. Fingerprints never hold modification times, so a checkout, a rebase or a second worktree does not invalidate anything, and a ledger can be shared between worktrees. Paths resolve through symbolic links component by component, as the kernel does, from the link texts of the tree being fingerprinted, so the base commit's links count for the base, whatever the working tree holds. A path counts with every link it passes and the file it reaches; a path that an absolute link or a `..` above the root takes outside the repository follows the filesystem's links there one component at a time, so it comes back into the repository wherever a step lands inside the root's real path, through an alias such as another link to the checkout too, and from there the tree's own link texts count again; a `..` after a component that is no directory, neither in the tree nor, for the working tree only, on disk, ends the path, as the kernel stops there; an import that passes a link to a target outside the repository counts with that link; a link to a directory counts with every file beneath it, followed through its own links; a modified or untracked link counts by the path it points to. Globs match the paths git stores, not paths beneath a linked directory. Ignored files, files outside the repository and the contents of submodules are never inputs; a checked-out submodule, and a git repository nested untracked in the working tree, count by the commit their HEAD names, or as unborn before their first commit; every git call runs without the repository-local variables a git hook passes on, such as `GIT_DIR` and `GIT_INDEX_FILE`, so a hook sees the repository and the index of its directory, while configuration given with `git -c` or `GIT_CONFIG_COUNT` still applies, as git does when it enters a submodule; a HEAD git cannot read stops the run with exit 2, and an import reaching into either counts as unparsed, so keep the plan and the reports in ignored paths.

A test file's fingerprint never holds the other test files selected beside it: hooks that a test module's `pytest_plugins` registers, state that importing it changes and the `sys.path` entries pytest puts in front for it reach every test of the same run, and so does a `conftest.py` that pytest finds only beneath a linked directory, so keep test modules independent of each other, or run each selected file in its own process. A test file whose name does not end in `.py`, such as a YAML or text file pytest collects through a conftest hook or `--doctest-glob`, gets no conftest and no import closure: name the conftests and modules it runs with in its `covers:` or a default rule.

`select` runs the configured `base-proof` command, so run it only on a checkout whose code you would run anyway.

### The `covers:` directive

A test declares what else it reads in a comment, in its own comment syntax. A value is a glob (`**` crosses directories, `*` does not) or, prefixed with `re:`, a regular expression over the repository-relative path; a line may hold several values separated by whitespace, so a regular expression spells a space as `\s`:

```python
# covers: roles/app/vars/main.yml
# covers: re:^docs/.*\.md$
```

```php
// covers: src/Payment/*.php
```

Recognised prefixes are `#`, `//`, `--`, `;`, `*`, `/*`, `{#` and `<!--`, then optional whitespace, `covers:` in lower case and at least one value on the same line; a value on a following line is not read. A line that opens with punctuation and, after nothing but punctuation and whitespace, names `covers:` or `cover:` in another way, such as `## covers:`, `/** covers:`, `{#- covers:`, `# - covers:`, `// @covers:`, `# Covers:`, `# covers :`, `# cover:`, a full-width colon or a `# covers:` whose values follow on the next lines, declares nothing, so `lint` fails it with its line number: a test that declares any other `covers:` takes no default rule, so such a line would otherwise leave its files out of the inputs. This line form is the only one that declares: a `covers:` after code on the same line, one without a recognised prefix, such as in a docstring or inside a block comment, and a value wrapped onto the next line declare nothing, and `lint`'s check for near misses is an aid that catches common slips, not every spelling, so keep each directive on its own line in exactly this form.

A directive may end in `reason:` and the reason it declares what it declares, such as `# covers: ** reason: walks the whole repository` or `<!-- covers: fixtures/** reason: the suite reads every fixture -->`, which XML still parses: the values stop at the word `reason:`, the comment closer is no part of the reason, and a directive whose first word is `reason:` declares no value, so `lint` fails it as a near miss.

A test that reads files but declares no `covers:` would be skipped while those files change. Default rules close that gap: the first rule whose `test` expression matches the test path supplies its `inputs`, filled with the expression's named groups, even when those inputs match no file, so a later, wider rule never applies to that test; after a rename, check that every rule's inputs still match files. A wide default such as `**` is safe and stays cheap, because a group of inputs shared by many tests is hashed once per run.

### Recording `covers:` with `observe`

`passledger observe --suite S` proposes `covers:` values for the Python test files whose effective inputs, their `covers:` values or else their default rule, select every file, such as those of the `**` default above; a test with narrower inputs, such as one of a role default, is passed over, and so is one whose directive gives a reason. It runs each such file with pytest in its own fresh interpreter, the one running passledger, so pytest and everything the suite imports must be importable there, from the repository root, with the suite's `runner-args` plus `-p passledger.observe -p no:xdist -p no:cacheprovider`, without `PYTEST_ADDOPTS`, with an empty fresh `PYTHONPYCACHEPREFIX` and with `PYTHONDONTWRITEBYTECODE=1`, one file after another. While a frame of a repository file is on the stack, it records every file opened, every directory listed and every `os.stat`, `os.lstat`, `os.access` and `os.readlink` call, a relative path resolved against the working directory of that moment and a compiled module mapped to its source, while the listings of Python's own imports do not count. A listed directory `D` proposes `D/**`, a missing path the `/**` of its parent directory, a directory that is only stat'ed `D/**` unless a recorded path beneath it or the test's own inputs anchor it, and any other path itself; writes, the `.git` directory, conftests, global inputs, the static import closure and git-ignored paths propose nothing, and a test whose run proposes nothing else is proposed its own path.

A test file is unrecordable, with its reason and without a proposal, when a repository frame starts a process, connects to SQLite or uses `ctypes`, when the run loads `lxml`, opens a path it cannot resolve or a compiled module without source, when a case is skipped, xfailed or fails, or when pytest collects nothing or stops with an error. A fixed allowlist of library probes that read no repository file does not count: ansible-core's `ctypes.util.find_library` lookups of libc and libcrypt with the `ldconfig` they start and the library they load, its `uuid.getnode` call with the `ip` or `ifconfig` that starts, and its libselinux load through `ctypes`. An entry matches the innermost library frame that starts the probe, never a test or repository frame, and the summary on standard error counts every ignored probe event.

`--write` replaces the `covers:` lines of every proposed file with one line holding the proposal. `--check` instead runs the test files whose inputs are narrower than every file and exits 1 when one reads outside its inputs, printing the directive that would fix it; an unrecordable file then fails with `# covers: **`. A proposal holds only what one run read, so `covers:` precision is only safe where CI runs every test or runs `observe --check`.

## Configuration ⚙️

passledger reads `[tool.passledger]` from the repository's `pyproject.toml`; a key it does not know, in the table or in a suite, fails every command with exit 2 naming the key:

```toml
[tool.passledger]
ledger = "/var/cache/myproject/ledger.sqlite3"
global = ["pyproject.toml", "**/conftest.py", "tests/utils/**"]
salt-env = ["RUNNER_IMAGE_DIGEST"]
python-roots = [".", "src"]
base = "origin/main"
base-proof = "scripts/ci-green.sh {sha} {suite}"
exempt = 'nocheck:\s*mirrored-unit-test\b[ \t\-:]*\S.{19,}'
baseline = "tests/untested-baseline.txt"

[[tool.passledger.suite]]
name = "unit-python"
tests = ["tests/unit/**/test_*.py"]
runner-args = ["--import-mode=importlib"]
require-covers = true

[[tool.passledger.mirror]]
source = '^src/(?P<dir>(?:.*/)?)(?P<stem>(?!__init__)[^/]+)\.py$'
test = "tests/unit/{dir}test_{stem:snake}.py"

[[tool.passledger.mirror]]
source = '^src/(?P<dir>(?:.*/)?)(?P<stem>[^/]+)\.php$'
test = "tests/unit/{dir}{stem:pascal}Test.php"

[[tool.passledger.default]]
test = '^tests/unit/plugins/(?P<plugin>[^/]+)/'
inputs = ["plugins/{plugin}/**"]

[[tool.passledger.default]]
test = '^tests/'
inputs = ["**"]
```

| Key | Meaning |
|---|---|
| `ledger` | SQLite file of the passes; `PASSLEDGER_DB` overrides it; inside the repository, whichever names it, it must be a path git ignores, together with its `-wal`, `-shm` and `-journal` files, so a commit cannot bring its own passes and the ledger's own files never enter a fingerprint; default `$XDG_CACHE_HOME/passledger/ledger.sqlite3` |
| `global` | globs whose files enter every fingerprint; only the root `pyproject.toml` and the conftest files count as runner configuration on their own, so list any other pytest configuration file, such as `pytest.ini`, `.pytest.ini`, `pytest.toml`, `tox.ini` or `setup.cfg`, here, else a change to it, such as `filterwarnings = error`, selects nothing |
| `salt-env` | environment variables whose values enter every fingerprint; list every variable that changes which cases run or what they test, such as one a conftest reads to add or skip cases, since no other environment value is an input |
| `python-roots` | repository-relative directories inside the repository absolute Python imports resolve from, `.` when unset; the `pythonpath` of `[tool.pytest.ini_options]` or of the native `[tool.pytest]` table in the same `pyproject.toml` joins them, while a directory that `pytest.toml`, `.pytest.toml`, `pytest.ini`, `setup.cfg`, `tox.ini`, an editable install or the environment puts on `sys.path`, such as `src` of a src layout or a directory in `PYTHONPATH` or in a `-o pythonpath=` of `PYTEST_ADDOPTS`, must be listed here, or imports from it count for no file and an edit of such a module selects nothing; passledger never reads `PYTHONPATH` or `PYTEST_ADDOPTS` itself, so list the directory here and the variable in `salt-env` |
| `base`, `base-proof` | a test whose fingerprint, computed over the files of `base`, equals its current one is skipped when `base-proof`, with `{sha}` replaced by the base commit and `{suite}` by the suite, exits 0, unless the ledger saw the test fail under that fingerprint; the base fingerprint takes the `salt-env` values of the running `select`, so `base-proof` must exit 0 only for a base whose tests of that suite passed with those same values; it runs without a shell, with no input, its output sent to standard error so the selection stays clean, and sees the ledger path in `PASSLEDGER_DB` and the suite in `PASSLEDGER_SUITE`, but none of the repository-local git variables a hook passes on, apart from configuration given with `git -c` or `GIT_CONFIG_COUNT`; `base` must not start with `-` |
| `exempt` | regular expression; a source whose text matches it is exempt from the mirror duty of `lint` |
| `baseline` | file inside the repository listing sources allowed to lack their mirrored test; `lint` fails a line whose source has a test by now, carries the exemption marker, matches no mirror rule or no longer exists, while a line a change adds is for review to refuse |
| `suite` | named sets of test globs, each with the `runner-args` that `observe` passes pytest for every file, such as those of the suite's CI run, where xdist options such as `-n` make the run fail, since `observe` disables xdist, and with `require-covers = true` to make `lint` fail every test file of the suite whose effective inputs, its `covers:` values or else its default rule, select every file, such as `**`, `**/*`, `re:.*` or `re:^`, unless a directive of it gives a reason; a mirrored source, the import closure and the global inputs never count as narrower |
| `mirror` | a regular expression with named groups over source paths, and the test path they map to; a field may carry `:snake` (dashes become underscores) or `:pascal` (PascalCase) |
| `default` | a regular expression with named groups over test paths, and the globs that are the inputs of a matching test without `covers:`; the first matching rule wins |

## Usage 🚀

```bash
mkdir -p build
passledger select --suite unit-python --plan build/plan.json > build/selected.txt || exit $?
status=0
if [ -s build/selected.txt ]; then
  env -u PYTEST_ADDOPTS pytest -p no:cacheprovider -p no:stepwise $(cat build/selected.txt) --junitxml build/unit.xml || status=$?
  if [ "$status" -eq 5 ]; then
    status=0
  fi
  if [ "$status" -le 1 ]; then
    passledger record --suite unit-python --plan build/plan.json build/unit.xml
  fi
fi
exit "$status"
```

A failing select, such as for a renamed suite, leaves the selection empty, so the example ends with its status before anything else runs, in a shell without `-e` too. An empty selection from a select that succeeded means every test passed before or is proven by the base; run nothing then, since a runner given no path, such as bare `pytest`, collects its whole default set. pytest exits 0 when every test passed, 1 when some failed and 5 when it collected none, as when the only selected file skips itself at module level, which records nothing and stays selected, so the example takes 5 for 0; any other status, such as 2 after an interrupt or a `pytest.exit` call, leaves a report of the cases that ran so far, so record only after 0 or 1; `|| status=$?` keeps a failing run from ending a shell started with `-e`, as CI runners start theirs, before record, and the last line hands pytest's status on. The run drops `PYTEST_ADDOPTS` and pytest's cache and stepwise plugins, since an option left there or in the cache, such as `--lf`, `--sw` or `-m`, runs only some cases of a selected file and would record a pass for all of them; an `--lf` or `--sw` in the pytest configuration then makes pytest exit 4, which records nothing.

| Command | Does |
|---|---|
| `select --suite S [--all] [--plan F] [PATH...]` | prints the test files to run; `--all` selects every test, `PATH` limits the suite, relative to the directory `-C` names or the working directory; a `PATH` that does not exist or lies outside the repository, and a suite or `PATH` holding no test file, exit 2, and so does a selected test path holding whitespace, a control character, a byte that is no UTF-8, a glob character (`*`, `?`, `[`, and `(` or `)` of bash's extended globs) or a part starting with `-`, or that starts with `@`, which `$(cat ...)` would split or expand or a runner read as an option or, as pytest does, as a file of arguments |
| `record --suite S --plan F REPORT...` | records a pass under the fingerprints of the plan `select` wrote for every test file whose cases all passed; a failed, errored or skipped case records nothing for its file and for every file holding a case of the same `classname` in any report of the call, a skipped case no single planned file owns, such as an inherited test filed under its base file, records nothing for every planned file its `file` attributes or `classname` name, and one that names none, such as a module-level skip, counts for nothing, and a failed or errored case also deletes an earlier pass recorded under the plan fingerprint it failed with and marks that fingerprint failed, even when its inputs changed since the plan, a passing case without `file` whose `classname` fits several planned files counts for none of them, a failure no planned file owns (on a test suite, in its failure counters, on a case placed outside the plan, on a case whose `file`, enclosing suite `file` and `classname` name different files, on a case whose `classname` fits several planned files, such as a collection error) records nothing for any report of the call and counts as a failure of every planned file, a test whose inputs changed since the plan records nothing and is named, a test passledger always runs records nothing without being named, and a report not newer than the plan records nothing at all, so on a filesystem with timestamps of one or two seconds, such as FAT or HFS+, a run that ends within the tick `select` wrote the plan in records nothing and its tests run again next time |
| `lint` | fails a source without its mirrored test, an exemption beside a test, a stale baseline line, a `covers:` value matching no file, a line that names `covers:` but declares no value and a test file `require-covers` fails, printing one line per finding, `<path>: <message>` or `<path>:<line>: <message>` with the path relative to the repository root and a control character written as `\xNN`, and exits 1 when it prints any; it never reads a file a link takes outside the repository |
| `observe --suite S [--write] [PATH...]` | prints per Python test file whose inputs select every file its `covers:` proposal or why it is unrecordable, and with `--write` writes the proposals into the files; `PATH` limits the suite as for `select`; see [Recording `covers:` with `observe`](#recording-covers-with-observe) |
| `observe --suite S --check [PATH...]` | exits 1 when a Python test file with narrower inputs reads outside them or is unrecordable, printing the directive that would fix it |
| `prune --older-than 30d` | deletes old pass rows; failure marks stay |
| `durations PATH...` | prints the last passing duration of test files as JSON |

JUnit test cases are assigned to a file by their `file` attribute or their suite's, a relative one read from the repository root, and otherwise by a `classname` that starts with the dotted path of a planned test file. A runner must therefore take the repository root as its own root, such as pytest with `--rootdir` set to it when a subdirectory holds its own pytest configuration; a case whose relative `file` leads above the root and names a planned file after its leading `..`, as pytest's `junit_family = "xunit1"` writes one for a runner rooted below the repository, counts as a failure no planned file owns, while a `file` outside the repository naming no planned file, such as that of a test inherited from an installed package, counts for no file. A report without `file` attributes, such as pytest's default `xunit2`, shows no runner root, so passledger cannot see a runner rooted below the repository there. A report that is no XML expat can read, such as one declaring Shift_JIS, exits 2 naming it and records nothing. `record` counts the cases a report holds, not the cases a file has, so record only after a run of the whole selected files, never after `-k`, `-m`, `--deselect`, `-x`, `--maxfail`, `--lf`, `--sw` or an interrupt, whether given on the command line, in `PYTEST_ADDOPTS` or in the `addopts` of the pytest configuration; an environment variable a conftest or test module reads to choose which cases run, such as a `RUN_SLOW` that adds slow cases or a parametrize list read from the environment, narrows the run the same way, so list each such variable in `salt-env`. `record` checks the inputs against the plan when it runs, not while the tests ran, and trusts the plan at `--plan` to be the one of the run that wrote the reports: give runs that overlap in one worktree their own plan and report paths, and do not change inputs while the tests run and change them back before `record`.

## Trust 🔒

passledger trusts the checkout it runs in, as CI trusts the workflow files of the same commit: the `[tool.passledger]` configuration with its `base` and `base-proof`, and every test, conftest and module, are taken as written. It finds the inputs an honest change forgets, not a change written to hide its own tests. A change that points `base` at its own commit, makes `base-proof` succeed, spells an import or an import path change so the static analysis above cannot see it, or simply rewrites a test to pass, shows all of that in its own diff, so review is where it is caught. Where the selection must not depend on the change under review, run `select --all`: `base` and `base-proof` are read only from the checkout, `base-proof` runs with the ledger's path in `PASSLEDGER_DB`, and the tests run as the same user, so neither the selection nor a ledger outside the checkout is out of the change's reach.

## License 📄

MIT, see [LICENSE](LICENSE).

## Author ✍️

Kevin Veen-Birkenbach <kevin@veen.world>
