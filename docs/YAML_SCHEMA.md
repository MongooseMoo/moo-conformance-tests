# YAML Test Schema

This document describes the full YAML schema for MOO conformance tests.

## Suite Structure

```yaml
name: suite_name              # Required: lowercase, underscores
description: "Human readable" # Optional
version: "1.0"               # Optional

server_db: "Anon1.db"        # Optional: managed-server DB fixture for this suite, resolved against --server-db-dir

requires:                     # Optional: dependencies
  builtins: [random, sqrt]   # Required builtins
  features: [maps, 64bit]    # Required server features
  config: [server_dir]       # Required config keys (see CLI Options)

setup:                        # Optional: runs before all tests
  permission: wizard
  code: |
    $test_obj = create($nothing);

teardown:                     # Optional: runs after all tests
  permission: wizard
  code: |
    recycle($test_obj);

tests:                        # Required: list of test cases
  - name: test_name
    ...
```

## Test Case Structure

```yaml
tests:
  - name: test_name           # Required: lowercase, underscores
    description: "Optional"   # Human-readable description
    permission: programmer    # Default: programmer (or "wizard")
    skip: false               # Or: "reason string"
    skip_if: "condition"      # Conditional skip (see below)
    requires:                 # Needs of this test beyond its suite's requires
      features: [maps]
      builtins: [mapkeys]

    # Code to execute - ONE of these:
    code: "expression"        # Expression - wrapped in "return <expr>;"
    statement: |              # Statement(s) - needs explicit return
      x = 5;
      return x * 2;
    verb: "#0:do_login"       # Verb call

    args: ["arg1", "arg2"]    # Arguments for verb calls
    argstr: "arg1 arg2"       # Argument string

    setup:                    # Test-level setup
      code: "x = 1;"

    teardown:                 # Test-level teardown (always runs)
      code: "x = 0;"

    expect:                   # Expected outcome
      value: 42               # Exact value match
```

## Expectation Types

Only ONE expectation type should be used per test:

### `value` - Exact Match
```yaml
expect:
  value: 42
  value: "hello"
  value: [1, 2, 3]
  value: {"a": 1}
```

### `error` - MOO Error
```yaml
expect:
  error: E_TYPE
  error: E_DIV
  error: E_PERM
```

### `type` - Type Check
```yaml
expect:
  type: int      # int, float, str, list, map, obj, err, anon
```

### `match` - Regex Match
```yaml
expect:
  match: "pattern.*"
```

### `contains` - Contains Value
```yaml
expect:
  contains: "needle"    # For strings
  contains: 42          # For lists
```

### `range` - Numeric Range
```yaml
expect:
  range: [1, 100]      # Inclusive: 1 <= value <= 100
```

### `notifications` - Expected Messages
```yaml
expect:
  notifications:
    - "Hello"
    - "World"
```

## Table-Driven Tests

Use `table` to expand one test template into multiple concrete tests. This is
intended for builtin arity and type-permutation matrices.

```yaml
tests:
  - name: typeof_{kind}
    table:
      columns: [kind, expr, expected]
      rows:
        - [int, "typeof(1)", 0]
        - [str, 'typeof("x")', 2]
    code: "{expr}"
    expect:
      value: "{expected}"
```

Rows may also be mappings:

```yaml
table:
  rows:
    - {case: int, expr: "typeof(1)", expected: 0}
    - {case: str, expr: 'typeof("x")', expected: 2}
```

A scalar that is exactly `{column}` is replaced with the row value without
changing its type, so `value: "{expected}"` can become an integer, float, list,
or map. Embedded placeholders are string substitutions, so `name: typeof_{kind}`
becomes `typeof_int`.

A row can carry needs that only the tests built from it have. A list row ends
with one extra `{requires: ...}` element; a mapping row has a `requires` key.
In a product table, a test gets the needs of every axis row it combines.

```yaml
table:
  columns: [kind, expr, expected]
  rows:
    - [int, "typeof(1)", 0]
    - [map, "typeof([1 -> 2])", 10, {requires: {features: [maps]}}]
    - {kind: bool, expr: "typeof(true)", expected: 14, requires: {features: [booleans]}}
```

## Features and Engine Profiles

`requires.features` (on a suite, a test, or a table row) may name only features
listed in `src/moo_conformance/features.yaml`; any other name fails to load.

An engine profile, `src/moo_conformance/profiles/<engine>.yaml`, declares every
feature in that file true or false, the options `OUTBOUND_NETWORK`,
`PROMOTE_NUMBERS` and `ONLY_32_BITS`, and every builtin the engine registers with
its `function_info()` argument range (`create: [1, 4]`; a maximum of -1 means no
limit).

A `requires.builtins` entry is a builtin name, or `name/N` when the test calls the
builtin with N arguments: `create/3` is met only by an engine whose `create`
accepts three arguments. Without a profile the range is read from the server's
`function_info()`.

With `--profile <engine>` (or a path to a profile file) the harness runs exactly
the tests whose declared features, builtins and `skip_if` conditions the profile
meets, and leaves the rest out at collection. Nothing is probed or inferred to
make that choice. The terminal summary lists results by required feature and
the count of tests left out per missing requirement; `--profile-report <path>`
writes the same as JSON.

Without `--profile`, features added with `features.yaml` count as present, so a
run with no profile still runs the whole suite.

The semantic matrix generator checks the committed matrices with
`uv run --frozen python -m moo_conformance.toast_semantic_matrix_generator --check`.
When preparing the annotated matrices in a data change, use `--annotate-features`
both to generate them and to check them.

## Skip Conditions

```yaml
skip: true                           # Always skip
skip: "Reason string"                # Skip with reason
skip_if: "feature.64bit"             # Skip if feature present
skip_if: "not feature.maps"          # Skip if feature absent
skip_if: "missing builtin.foo"       # Skip if builtin missing
```

## CLI Options

| Option | Default | Description |
|--------|---------|-------------|
| `--moo-host` | `localhost` | MOO server host |
| `--moo-port` | `7777` | MOO server port |
| `--server-command` | none | Shell command to start a managed MOO server (supports `{port}` and `{db}` placeholders) |
| `--restart-server-command` | none | Command that starts the server when a `restart_server` step keeps the working database, so a second engine boots from the first engine's checkpoint (same placeholders; requires `--server-command`). See "Restarting as Another Engine" in the README |
| `--server-db` | bundled Test.db | Database file for managed server |
| `--server-db-dir` | none | Directory containing canned DB fixtures referenced by `server_db` |
| `--moo-server-dir` | none | Path to the MOO server's working directory |
| `--moo-log-file` | none | Path to the MOO server's log file |
| `--moo-login-script-env` | none | Environment variable containing newline-separated raw login commands; use `{user}` where the requested MOO user should be inserted |
| `--moo-skip-standard-properties` | false | Skip automatic Test.db standard property initialization on connect |

### `--moo-server-dir`

The server's working directory on the host filesystem. Required by tests that use `assert_file` or `write_file` steps, since those steps resolve file paths relative to this directory.

When `--server-command` is used, the server directory is auto-detected from the managed server's temporary directory. When running against an external server, pass this option explicitly.

### `--moo-log-file`

Path to the server's log output file. Required by tests that use `assert_log` steps, since those steps read the log file to verify that expected entries were written.

When `--server-command` is used, the log file path is auto-detected from the managed server. When running against an external server, redirect the server's stdout/stderr to a file and pass that path.

## Config Requirements

The `requires.config` field lists config keys that must be available for the suite to run. If any required key is not provided, all tests in the suite are skipped.

```yaml
requires:
  config: [server_dir]          # Single key
  config: [server_dir, log_file] # Multiple keys
```

Available config keys:

| Key | Provided by | Description |
|-----|-------------|-------------|
| `server_dir` | `--moo-server-dir` | Server's working directory |
| `log_file` | `--moo-log-file` | Server's log file path |
| `managed_server` | `--server-command` | Managed server lifecycle is active |
| `server_db_dir` | `--server-db-dir` | Directory containing canned DB fixtures referenced by `server_db` |

When a required config key is missing, the test is skipped with a message indicating which `--moo-*` option to use.

## Multi-Step Tests

For complex tests requiring multiple steps with variable capture:

```yaml
tests:
  - name: create_and_verify
    steps:
      - run: "create($nothing)"
        capture: obj
        as: wizard
      - run: "valid({obj})"
        expect:
          value: 1
    cleanup:
      - run: "recycle({obj})"
        as: wizard
```

### Step Fields

Each step must have exactly ONE action field. The common fields (`capture`, `as`, `expect`) can be combined with any action.

**Action fields** (exactly one per step):

| Field | Description |
|-------|-------------|
| `run` | MOO code to execute |
| `command` | Raw command to send (no `;` prefix, for testing command parser) |
| `verb_setup` | Declarative verb creation (see below) |
| `new_connection` | Open a new socket connection |
| `send` | Send raw text on a specific connection |
| `close_connection` | Close a named connection |
| `wait` | Pause for N milliseconds |
| `assert_log` | Verify server log contains expected text |
| `assert_file` | Verify file existence and contents on disk |
| `write_file` | Create a file on the test host |
| `chmod` | Set POSIX permissions on a confined existing file or directory |
| `write_stdin` | Write text to the managed server process stdin |
| `restart_server` | Restart managed server process in-place (managed mode only) |

**Common fields** (optional, on any step):

| Field | Description |
|-------|-------------|
| `capture` | Variable name to store result |
| `as` | Permission level for this step |
| `expect` | Assertion on this step's result |
| `poll_ms` | `run` steps with `expect` only: rerun the code until the expectation holds, failing with the last result after N milliseconds (see below) |

### Variable Substitution

Use `{varname}` to substitute captured values:

```yaml
steps:
  - run: "2 + 2"
    capture: x
  - run: "{x} + 1"    # Becomes "4 + 1"
    expect:
      value: 5
```

Variable types are converted appropriately:
- Objects: `{obj}` → `#8`
- Errors: `{err}` → `E_PERM`
- Strings: `{str}` → `"foo"`
- Numbers: `{num}` → `42`

### Step Type Details

#### `wait` - Pause Between Steps

Pauses execution for a specified number of milliseconds. No socket communication occurs during the wait. Use it only when the elapsed time is what the test checks (a delay or timeout that must pass, or a window in which something must *not* happen). To wait for something to happen, use `poll_ms`, `assert_log.timeout_ms`, `assert_file.timeout_ms`, `restart_server.checkpoint_timeout_ms`, or a raw read with an output expectation instead.

| Field | Type | Description |
|-------|------|-------------|
| `wait` | `int` | Duration in milliseconds |

The runner calls `time.sleep(wait / 1000)` and then continues to the next step.

#### `poll_ms` - Wait for an Expected Result

On a `run` step with `expect`, `poll_ms` reruns the code every 50 ms until the
expectation holds. If it still fails after `poll_ms` milliseconds, the step fails
with the last result. Without `poll_ms`, the code runs once.

```yaml
steps:
  - run: |
      fork (0)
        #0.__prop = 42;
      endfork
      return "forked";
  - run: "return #0.__prop;"
    expect:
      value: 42
    poll_ms: 10000
```

Use it only for read-only code. The value it waits for must not hold before the
event, and once reached it must not change later in the scenario. A check built to
catch an extra or late event ("exactly once", an expected absence) needs a fixed
`wait` instead, because a poll can pass before the extra event arrives.

#### Raw reads wait for their output expectation

A `send`, `send_bytes` or `read_connection` step with an `expect.output` waits up to
10 s for output that satisfies it. It then keeps reading until 0.1 s pass with no
data, so extra lines still reach an `exact` assertion. When no output already
satisfies the expectation (for example `exact: []`), the read instead ends after
0.5 s of silence, so nothing arriving is a real observation. A raw read with no
expectation ends at silence: 0.5 s before any data, 0.1 s after data.

#### `assert_log` - Verify Server Log Content

Checks that the server's log file contains expected text. Only examines log entries written since the current test started (the runner records the log file offset at the beginning of each test).

Requires: `--moo-log-file` (or auto-detected via `--server-command`). Suites should declare `requires.config: [log_file]` so tests are skipped when the log file is not configured.

```yaml
steps:
  - run: |
      return server_log("MY_TEST_MARKER");
  - assert_log:
      contains: "MY_TEST_MARKER"
      timeout_ms: 10000
```

| Field | Type | Description |
|-------|------|-------------|
| `assert_log.contains` | `str` | Text to search for in recent log entries |
| `assert_log.contains_any` | `list[str]` | Require at least one listed diagnostic in recent entries; list and strings must be nonempty |
| `assert_log.not_contains` | `str` | Text that must be absent from recent log entries |
| `assert_log.timeout_ms` | `int` | Reread the log every 50 ms for up to this long until `contains`/`contains_any` text appears (default `0`: check once). Not allowed with `not_contains` |

If the text is not found, the assertion fails with an excerpt of the log content written since the test started.
When multiple predicates are supplied, all must hold. Use `contains_any` for
implementation-specific diagnostics of the same tested failure, while retaining
the behavioral assertions that establish that failure.

#### `assert_file` - Verify File on Disk

Checks that a file on the host filesystem exists (or does not exist) and optionally contains expected text. The file path is resolved relative to the server's working directory (`server_dir`). A path safety check prevents directory traversal outside `server_dir`.

Requires: `--moo-server-dir` (or auto-detected via `--server-command`). Suites should declare `requires.config: [server_dir]`.

```yaml
steps:
  - run: |
      h = file_open("output.txt", "w-tn");
      file_writeline(h, "hello");
      file_close(h);
      return 1;
  - assert_file:
      path: "files/output.txt"
      exists: true
      contains: "hello"
```

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `assert_file.path` | `str` | (required) | File path relative to `server_dir` |
| `assert_file.exists` | `bool` | `true` | Whether the file should exist |
| `assert_file.contains` | `str` | `null` | Substring to find in file contents (only checked when `exists` is true) |

Note: Toast's file I/O builtins place files under a `files/` subdirectory within the server's working directory, so `assert_file` paths for MOO-created files typically start with `files/`.

#### `write_file` - Create File on Test Host

Writes a file to the host filesystem before MOO code executes. Useful for creating test fixtures that MOO code will read via `file_open`. The path is resolved relative to `server_dir` with the same safety checks as `assert_file`. Parent directories are created automatically if they do not exist.

Requires: `--moo-server-dir` (or auto-detected via `--server-command`). Suites should declare `requires.config: [server_dir]`.

```yaml
steps:
  - write_file:
      path: "files/input.txt"
      content: "test data from host"
  - run: |
      h = file_open("input.txt", "r-tn");
      data = file_readline(h);
      file_close(h);
      return data;
    expect:
      value: "test data from host"
```

| Field | Type | Description |
|-------|------|-------------|
| `write_file.path` | `str` | File path relative to `server_dir` |
| `write_file.content` | `str` | Content to write to the file |

#### `write_stdin` - Write to Managed Server Stdin

Writes text to the stdin pipe of the managed server process. This is for
server builtins that read from process stdin rather than from a player socket.
The runner writes the exact string supplied; include `\n` when the target
server waits for a full line.

Requires: `--server-command`. Suites should declare
`requires.config: [managed_server]`.

```yaml
steps:
  - run: |
      fork (0)
        #0.stdin_result = read_stdin();
      endfork
      return 1;
  - write_stdin: "payload\n"
  - wait: 200
  - run: "return #0.stdin_result;"
    expect:
      value: "payload"
```

| Field | Type | Description |
|-------|------|-------------|
| `write_stdin` | `str` | Text to write to process stdin |
| `write_stdin.text` | `str` | Alternate mapping form for the same text |

#### `restart_server` - Restart Managed Server

`reset_db: true` reloads the suite's original database fixture. The default
adopts checkpoint output, including a graceful signal shutdown dump. An explicit
`restart_server` may follow `wait_for_server_exit`; live steps are rejected until
that restart. `reset_db` cannot be combined with `checkpoint_timeout_ms`.

With `--restart-server-command`, a restart without `reset_db` starts the server
with that command instead, on the database the previous process wrote; a
`reset_db` restart uses `--server-command`. Tests with a restart that keeps the
database carry the `kept_db_restart` pytest marker.

`ignore_sighup: true` launches the process with inherited POSIX SIGHUP ignore,
using exec so signals still target the server PID. The next ordinary restart
restores the normal launch behavior.

`arguments: ["--start-line", "return 1;"]` inserts literal argv tokens immediately
after the executable for this launch only. Tokens are not shell commands and are
not expanded as command-template placeholders. Relative paths are relative to
the managed server directory. The next restart without `arguments` uses the
original command. The value must be a list of strings without NUL characters.

#### `signal_server` and `rename_file` - Host Operations

```yaml
requires:
  config: [managed_server, posix_signals, server_dir]
tests:
  - name: signal_shutdown
    steps:
      - signal_server: SIGTERM
      - wait_for_server_exit: {timeout_ms: 5000, exit_code: 0}
      - restart_server: {reset_db: true}
```

`signal_server` delivers a named OS signal to the directly managed process.
Command wrappers must exec the server. It never signals a process group or an
external server. POSIX cases must require `posix_signals`; Windows reports a
configuration skip and can still load the YAML and run portable harness tests.
Native Windows SIGTERM termination is not equivalent to POSIX graceful handling.

Log reopen cases also require `named_log_file`, provided when `--server-command`
uses `{log}` to give the server its named log path. For Toast, use `--log {log}`.
The placeholder resolves to `server.log` in the managed directory.

`rename_file: {path: toast.log, to: toast.rotated.log}` renames a regular file
inside `server_dir`, rejects paths outside that directory and existing
destinations, and supports log rotation and adopting panic dumps before restart.

#### `chmod` - Host Permissions

`chmod: {path: ".", mode: "500"}` removes write permission from `server_dir`.
The path must already exist inside `server_dir`; the directory itself is allowed.
The mode is a quoted three-digit octal string, with no special permission bits.
The action also works in `cleanup`, independently of the transport:

```yaml
cleanup:
  - chmod: {path: ".", mode: "700"}
```

Cases that depend on permission denial must require
`config: [managed_server, server_dir, unprivileged_posix]`. Root can bypass
permission denial, and native Windows does not enforce POSIX directory modes.
The managed server's temporary directory starts with mode `700`.

#### Checkpoint Restart

Restarts the managed server process in-place and reconnects the test transport
as the current user. This preserves the managed server working directory and
database copy, so persistence across `dump_database()` can be tested.

Requires: `--server-command`. Suites should declare
`requires.config: [managed_server]`.

```yaml
steps:
  - run: "return dump_database();"
    as: wizard
  - restart_server:
      checkpoint_timeout_ms: 5000
      wait_ms: 300
  - run: "return some_persisted_value();"
```

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `restart_server.wait_ms` | `int` | `0` | Optional pause after reconnect before the next step |
| `restart_server.checkpoint_timeout_ms` | `int` | omitted | Require a fresh published checkpoint before stopping; fail at this deadline instead of reloading an old database |

For checkpoint persistence tests, use `checkpoint_timeout_ms` instead of a fixed
sleep. It waits for a regular completed output at one of the managed server's
known checkpoint paths (`.new`, `.out`, `.new.db`, or `.out.db`), changed since
the test began or the last managed launch. Temporary checkpoint files do not
qualify. The selected output is copied into the input database **before** stopping
the process, so a graceful-shutdown dump cannot substitute for the requested
checkpoint. A timeout leaves the server running and does not adopt stale output.
Request one checkpoint per test/restart boundary; this freshness check does not
distinguish multiple checkpoint requests within that same boundary. It supports
servers that publish completed checkpoints by replacing these output files.

## Test File Index

### Fork Tests (`_tests/fork/`)

| File | Description |
|------|-------------|
| `fork_timing.yaml` | Fork timing behavior: zero-delay fork execution, delayed task visibility in `queued_tasks()`, and `kill_task()` preventing execution. Uses `poll_ms` to wait for forked tasks to run, and a fixed `wait` where a killed task must not run. |

### Server Tests (`_tests/server/`)

| File | Description |
|------|-------------|
| `dump_database.yaml` | `dump_database()` builtin: return value, checkpoint log entry via `assert_log`, wizard-only permission. Requires `log_file` config. |
| `dump_persistence.yaml` | Regression for persistence across `dump_database()` + managed restart; verifies inherited property overrides survive reload. Requires `managed_server` config. |
| `startup_repair_*.yaml` | ToastStunt canned DB startup-repair coverage: invalid object references, invalid object types, hierarchy cycles, inconsistency repair, and pending-finalization output DB checks. Requires `managed_server`, `server_db_dir`, `log_file`, and `server_dir` as needed. |

### Builtin Tests (`_tests/builtins/`)

| File | Description |
|------|-------------|
| `server_log.yaml` | `server_log()` builtin: basic logging, logging with level parameter, wizard-only permission. Uses `assert_log` to verify log entries. Requires `log_file` config. |
| `fileio_verified.yaml` | File I/O builtins with disk verification: write/read roundtrip, write persistence via `assert_file`, file removal, directory listing, mkdir/rmdir, and `file_stat`. Requires `server_dir` config. |
| `fileio_errors.yaml` | File I/O error conditions: opening nonexistent files (`E_FILE`), writing to closed handles (`E_INVARG`), path traversal attempts (`E_INVARG`). |
| `fileio_host_write.yaml` | Integration test for `write_file` step type: writes a file from the test host, verifies MOO can read it via `file_open`/`file_readline`, then cleans up. Requires `server_dir` config. |

## Error Codes

| Code | Description |
|------|-------------|
| `E_TYPE` | Type mismatch |
| `E_DIV` | Division by zero |
| `E_PERM` | Permission denied |
| `E_PROPNF` | Property not found |
| `E_VERBNF` | Verb not found |
| `E_VARNF` | Variable not found |
| `E_INVIND` | Invalid index |
| `E_RANGE` | Range error |
| `E_ARGS` | Wrong number of arguments |
| `E_INVARG` | Invalid argument |
| `E_RECMOVE` | Recursive move |
| `E_MAXREC` | Maximum recursion exceeded |
| `E_NACC` | Not accessible |
| `E_QUOTA` | Quota exceeded |
| `E_FLOAT` | Floating point error |
| `E_FILE` | File I/O error |
| `E_EXEC` | Execution error |
| `E_INTRPT` | Interrupted |

## MOO Types

| Type | Description |
|------|-------------|
| `int` | Integer |
| `float` | Floating point |
| `str` | String |
| `list` | List `{1, 2, 3}` |
| `map` | Map `["a" -> 1]` |
| `obj` | Object reference `#123` |
| `err` | Error value `E_TYPE` |
| `anon` | Anonymous object `*#123` |

## Complete Example

```yaml
name: math_builtins
description: Tests for math builtin functions

requires:
  builtins: [sqrt, sin, cos, random]

setup:
  permission: wizard
  code: |
    add_property(#0, "test_val", 100, {#0, "rc"});

teardown:
  permission: wizard
  code: |
    delete_property(#0, "test_val");

tests:
  - name: sqrt_integer
    code: "sqrt(4)"
    expect:
      value: 2.0

  - name: sqrt_float
    code: "sqrt(2.0)"
    expect:
      range: [1.41, 1.42]

  - name: sqrt_negative
    code: "sqrt(-1)"
    expect:
      error: E_INVARG

  - name: random_range
    code: "random(10)"
    expect:
      type: int
      range: [1, 10]

  - name: trig_identity
    description: "sin^2 + cos^2 = 1"
    statement: |
      x = 0.5;
      return sin(x)^2 + cos(x)^2;
    expect:
      range: [0.999, 1.001]

  - name: property_access
    code: "#0.test_val"
    expect:
      value: 100
```
