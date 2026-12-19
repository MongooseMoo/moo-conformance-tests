# MOO Conformance Tests

A portable conformance test suite for MOO (MUD Object Oriented) language implementations. Tests are defined in YAML format and can be run against any MOO server via TCP socket.

## Features

- **YAML-based tests**: Declarative, easy to read and write
- **Socket transport**: Tests any MOO server over TCP
- **pytest integration**: Standard Python testing workflow
- **pip installable**: `pip install moo-conformance-tests`
- **Bundled database**: Includes Test.db for toaststunt compatibility
- **Managed restart coverage**: Exercises checkpoint persistence across a real process restart

## Quick Start

### Install

```bash
pip install moo-conformance-tests
# or with uv
uv add moo-conformance-tests
```

### Run Tests

1. Start your MOO server on port 7777:
   ```bash
   # Example with toaststunt
   ./moo Test.db Test.out.db -p 7777
   ```

2. Run the conformance tests:
   ```bash
   moo-conformance --moo-port=7777

   # or via pytest directly
   pytest --pyargs moo_conformance --moo-port=7777
   ```

### Run Without Installing

```bash
# Run directly from PyPI (no install needed)
uv tool run moo-conformance-tests --moo-port=7777

# Or from a local checkout
uv run moo-conformance --moo-port=7777
```

3. Lint for duplicate test definitions:
   ```bash
   moo-lint-duplicates
   # or from source
   uv run moo-lint-duplicates
   ```

   Auto-clean duplicate content definitions:
   ```bash
   # keep most descriptive test in each duplicate group (default strategy)
   moo-lint-duplicates --only content --fix-content

   # deterministic alternatives
   moo-lint-duplicates --only content --fix-content --keep-strategy first
   moo-lint-duplicates --only content --fix-content --keep-strategy last
   moo-lint-duplicates --only content --fix-content --keep-strategy longest-name
   ```

   Duplicate matching is exact structural matching after normalization
   (dictionary key order normalized; `name` ignored; `description` ignored by default).
   It is not fuzzy semantic equivalence.

   Semantic-lite duplicate checks (uses `moo-interp` parser/compiler):
   ```bash
   # run semantic check only
   moo-lint-duplicates --only semantic

   # run names/content checks plus semantic check
   moo-lint-duplicates --semantic

   # auto-clean semantic duplicates
   moo-lint-duplicates --only semantic --fix-semantic
   ```

   Semantic mode is bytecode-equivalence based for runnable MOO snippets
   (`code`, `statement`, `run` fields). It is stronger than text matching,
   but still not full program-equivalence.

### From Source

```bash
git clone https://github.com/MongooseMoo/moo-conformance-tests
cd moo-conformance-tests
uv sync
uv run pytest tests/ --moo-port=7777
```

## Managed Server Mode

Instead of starting a server yourself, pass `--server-command` and the tool handles the lifecycle automatically. Use `{port}` and `{db}` placeholders in the command template:

```bash
# Toaststunt
moo-conformance --server-command "./moo {db} {db}.out -p {port}" -v

# Barn (flag args)
moo-conformance --server-command "./barn serve --db {db} --port {port}" -v

# With a specific port
moo-conformance --server-command "./moo {db} {db}.out -p {port}" --moo-port 9898 -v

# With a custom database file
moo-conformance --server-command "./moo {db} {db}.out -p {port}" --server-db ./MyTest.db -v
```

The tool copies the database to a temp directory (servers write checkpoints alongside it), starts the server, waits for it to accept connections, runs the tests, and cleans everything up on exit. When `--moo-port` is omitted, a free port is selected automatically.

An `allocate_port` step can set `reserve_before_start: true` to reserve its
test-owned TCP port before a managed server starts. The command template's
`{fixture_ports}` expands to the comma-separated reserved port numbers, or to
an empty string when no selected step requests one. A reservation is released
when the step captures its port so the test can start its listener. Managed
restarts retain the same command argument and any unused reservations.

### Checkpoint and Restart Coverage

Tests containing a `restart_server` step require managed server mode. Before
stopping the process, the harness adopts the checkpoint produced by the test;
it then restarts from that database and reconnects as the previous user. A
`down_ms` value can keep the process offline long enough to test remaining and
overdue task schedules.

The Toast-oracle audit suites cover queued and suspended task state, anonymous
and WAIF values in suspended VMs, interrupted `read()`, `read_http()`, and
`exec()` waits, former-connection startup ordering, `last_move`, and checkpoint
hook ordering and persistence boundaries.

### Restarting as Another Engine

`--restart-server-command` takes a second command template with the same
placeholders. A `restart_server` step that keeps the working database then
starts the server with this command, so a second engine boots from the
checkpoint the `--server-command` engine wrote:

```bash
# Barn writes the checkpoint, Toast resumes from it
moo-conformance -m "admission or kept_db_restart" \
  --server-command "./barn serve --db {db} --port {port}" \
  --restart-server-command "./moo {db} {db}.new -p {port}"
```

- Every launch from a fresh database uses `--server-command`: the first start,
  `restart_server: {reset_db: true}`, a suite `server_db` switch, and the
  relaunch after `wait_for_server_exit`.
- Later kept-database restarts in the same test stay on the restart command.
- When the next test begins, the harness relaunches `--server-command` from a
  fresh copy of the suite database and runs the suite setup again. Database
  state therefore does not carry from a kept-database restart test into the
  test after it.
- A test with a kept-database restart must meet its `requires` and `skip_if`
  conditions on both engines. The harness runs the restart command's engine on
  a second fresh database and port for the whole session to answer those
  probes. If that engine writes `{manifest}`, the manifest is checked against
  `--oracle-profile-manifest` and its `features` are used.
- If the restart command's server exits or never accepts connections, that
  test fails with the server log tail and the session continues.
- The `kept_db_restart` marker selects exactly the tests that have a
  kept-database `restart_server` step.

Managed signal cases cover graceful shutdown, panic dumps and recovery,
user signal hooks, log rotation, checkpoint and exec child completion, and
timer handling. See [Toast signal handling](docs/SIGNALS.md) for the source
inventory, run command, and native Windows / WSL requirements.

## Command Line Options

| Option | Default | Description |
|--------|---------|-------------|
| `--moo-host` | `localhost` | MOO server hostname |
| `--moo-port` | `7777` | MOO server port |
| `--server-command` | *(none)* | Shell command to start a MOO server (`{port}` and `{db}` placeholders) |
| `--restart-server-command` | *(none)* | Command for restarts that keep the working database; see [Restarting as Another Engine](#restarting-as-another-engine) |
| `--server-db` | bundled `Test.db` | Database file for managed server |

## Test Categories

Tests are organized by category:

| Directory | Description |
|-----------|-------------|
| `basic/` | Expression tests (arithmetic, strings, lists) |
| `builtins/` | Builtin function tests |
| `language/` | Language construct tests (loops, equality) |
| `server/` | Server feature tests |
| `objects/` | Object system tests |
| `features/` | Advanced feature tests |
| `audit/` | Toast-oracle behavioral and persistence audits |

Run specific categories:
```bash
# Run only arithmetic tests
moo-conformance -k "arithmetic" --moo-port=7777

# Run all builtin tests
moo-conformance -k "builtins" --moo-port=7777
```

## Running Against Toaststunt

The test suite was developed against [toaststunt](https://github.com/lisdude/toaststunt), the reference MOO implementation.

```bash
# Start toaststunt
cd /path/to/toaststunt
./moo Test.db Test.out.db -p 9898

# Run tests
moo-conformance --moo-port=9898 -v
```

See [docs/TOASTSTUNT.md](docs/TOASTSTUNT.md) for detailed setup instructions.

## YAML Test Format

Tests are defined in YAML files:

```yaml
name: arithmetic
description: Basic arithmetic operations

tests:
  - name: addition
    code: "1 + 1"
    expect:
      value: 2

  - name: division_by_zero
    code: "1 / 0"
    expect:
      error: E_DIV

  - name: random_range
    code: "random(10)"
    expect:
      range: [1, 10]
```

See [docs/YAML_SCHEMA.md](docs/YAML_SCHEMA.md) for the full schema.

## Programmatic Usage

```python
from moo_conformance import SocketTransport, YamlTestRunner, discover_yaml_tests

# Connect to server
transport = SocketTransport("localhost", 7777)
transport.connect("wizard")

# Execute code directly
result = transport.execute("1 + 1")
print(result.value)  # 2

# Run all tests programmatically
runner = YamlTestRunner(transport)
for yaml_path, suite, test in discover_yaml_tests():
    runner.run_suite_setup(suite)
    runner.run_test(test)
```

## Test Database

The package includes `Test.db`, a minimal MOO database for testing. Access it via:

```python
from moo_conformance import get_db_path
db_path = get_db_path()
```

## Contributing Tests

1. Create a YAML file in the appropriate category
2. Follow the schema in [docs/YAML_SCHEMA.md](docs/YAML_SCHEMA.md)
3. Test against toaststunt to verify expected behavior
4. Submit a pull request

See [docs/CONVERTING.md](docs/CONVERTING.md) for converting tests from other formats.

## License

MIT License - see [LICENSE](LICENSE) for details.

## Related Projects

- [toaststunt](https://github.com/lisdude/toaststunt) - Reference MOO implementation
- [cow_py](https://github.com/MongooseMoo/cow_py) - Python MOO server
- [moo_interp](https://github.com/MongooseMoo/moo_interp) - Python MOO interpreter
