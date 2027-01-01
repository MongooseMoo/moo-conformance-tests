"""YAML schema for MOO conformance tests.

Defines dataclasses for test suites, test cases, and expectations.
Provides validation and conversion from raw YAML data.

MULTI-STEP TEST SUPPORT
=======================

For complex tests requiring dynamic setup, variable capture between steps,
or cleanup that must always run, use the `steps` and `cleanup` fields.

Some suites also target a specific managed-server database fixture via the
optional `server_db` field. When used, it selects the database file that the
managed server should start from for that suite.

Basic Example:
-------------
```yaml
tests:
  - name: capture_and_use
    steps:
      - run: "2 + 2"
        capture: x
      - run: "{x} + 1"
        expect:
          value: 5
```

Object Lifecycle Example:
------------------------
```yaml
tests:
  - name: create_and_cleanup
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

Dynamic Limits Example:
----------------------
```yaml
tests:
  - name: dynamic_limit_test
    steps:
      - run: "value_bytes({1, 2}) - value_bytes({})"
        capture: pad
        as: wizard
      - run: "compute_list_size()"
        capture: size
      - run: "$server_options.max_list_value_bytes = {pad} + {size}; load_server_options();"
        as: wizard
      - run: "create_oversized_list()"
        expect:
          error: E_QUOTA
```

Table-Driven Example:
---------------------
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

Table rows may also be mappings. For larger matrices, use `product` instead of
`rows`; each product entry is a row axis, and the test expands over the
cartesian product of those axes.

```yaml
tests:
  - name: pair_{left_kind}_{right_kind}
    table:
      product:
        - columns: [left_kind, left_expr]
          rows:
            - [int, "1"]
            - [str, '"x"']
        - columns: [right_kind, right_expr]
          rows:
            - [err, "E_ARGS"]
            - [list, "{}"]
    code: "some_builtin({left_expr}, {right_expr})"
```

A scalar that is exactly `{name}` is replaced with the row value without changing
its type; embedded placeholders are replaced as strings.

STEP FIELDS
===========

run: str (required)
    MOO code to execute. Multi-line code is supported.
    Use `return` at the end to capture the result.

capture: str (optional)
    Variable name to store the step's result.
    Use {varname} in subsequent steps to substitute.

as: str (optional)
    Permission level for this step (wizard, programmer).
    Reconnects with specified permission before executing.

expect: Expectation (optional)
    Assertion on this step's result.
    Supports: value, error, type, match, contains, range.

CLEANUP STEPS
=============

cleanup: list[TestStep]
    Steps that ALWAYS run, even if earlier steps fail.
    Use for resource cleanup (recycle objects, delete properties).
    Can use captured variables from earlier steps.

VARIABLE SUBSTITUTION
====================

{varname} in `run` code is replaced with the captured value:
- Object refs (#8) are unquoted: valid({obj}) → valid(#8)
- Error codes (E_PERM) are unquoted: {err} → E_PERM
- Strings are quoted: "{name}" → "\"foo\""
- Numbers pass through: {count} → 42

SKIP CONDITIONS
===============

skip_if: str
    Condition to skip the test. Supported:
    - "feature.64bit" - Skip if 64-bit feature is present
    - "not feature.maps" - Skip if maps feature is NOT present
    - "missing builtin.foo" - Skip if builtin 'foo' is not implemented
    - Conditions may be joined with the exact " or " operator
"""

import re
from copy import deepcopy
from dataclasses import dataclass, field
from itertools import product
from typing import Any

from .conditions import (
    SUPPORTED_CONFIG_REQUIREMENTS,
    parse_min_version,
    parse_skip_conditions,
)
from .features import check_feature_names
from .moo_literals import value_to_moo
from .moo_types import MooKey, MooValue

SUITE_FIELDS = frozenset(
    {
        "name",
        "description",
        "version",
        "skip",
        "server_db",
        "requires",
        "setup",
        "teardown",
        "tests",
        "provides",
        "assumes",
    }
)
REQUIREMENTS_FIELDS = frozenset({"builtins", "features", "min_version", "config"})
SETUP_TEARDOWN_FIELDS = frozenset({"permission", "code"})
TEST_FIELDS = frozenset(
    {
        "name",
        "description",
        "skip",
        "skip_if",
        "permission",
        "setup",
        "teardown",
        "code",
        "statement",
        "verb",
        "steps",
        "args",
        "argstr",
        "expect",
        "cleanup",
        "timeout_ms",
        "provides",
        "assumes",
        "table",
        "requires",
    }
)
TEST_REQUIREMENTS_FIELDS = frozenset({"builtins", "features"})
EXPECTATION_FIELDS = frozenset(
    {
        "value",
        "error",
        "type",
        "match",
        "contains",
        "range",
        "satisfies",
        "notifications",
        "output",
    }
)
OUTPUT_EXPECT_FIELDS = frozenset({"exact", "match", "contains"})
TABLE_FIELDS = frozenset({"rows", "product", "columns"})
TABLE_PRODUCT_AXIS_FIELDS = frozenset({"rows", "columns"})
# Every step has exactly one of these fields.
STEP_ACTIONS = (
    "run",
    "command",
    "verb_setup",
    "allocate_port",
    "new_connection",
    "send",
    "send_bytes",
    "read_connection",
    "close_connection",
    "wait",
    "assert_log",
    "assert_file",
    "write_file",
    "write_stdin",
    "restart_server",
    "wait_for_server_exit",
    "signal_server",
    "rename_file",
    "chmod",
)
# What a step's expectation is checked against: the value its code returned, or
# the lines it read. The other actions have nothing to check.
RESULT_ACTIONS = frozenset({"run", "verb_setup"})
OUTPUT_ACTIONS = frozenset({"command", "send", "send_bytes", "read_connection"})
# Steps that still work after the managed server has exited.
ACTIONS_WITHOUT_SERVER = frozenset({"assert_log", "assert_file", "rename_file"})
POSIX_SIGNAL_NAMES = frozenset(
    {
        "SIGHUP",
        "SIGINT",
        "SIGQUIT",
        "SIGILL",
        "SIGTRAP",
        "SIGABRT",
        "SIGBUS",
        "SIGFPE",
        "SIGKILL",
        "SIGUSR1",
        "SIGSEGV",
        "SIGUSR2",
        "SIGPIPE",
        "SIGALRM",
        "SIGTERM",
        "SIGCHLD",
        "SIGCONT",
        "SIGSTOP",
        "SIGTSTP",
        "SIGTTIN",
        "SIGTTOU",
        "SIGURG",
        "SIGXCPU",
        "SIGXFSZ",
        "SIGVTALRM",
        "SIGPROF",
        "SIGWINCH",
        "SIGIO",
        "SIGPWR",
        "SIGSYS",
    }
)
STEP_FIELDS = frozenset(STEP_ACTIONS) | {"capture", "as", "expect", "poll_ms"}
ACTION_PAYLOAD_FIELDS = {
    "verb_setup": frozenset({"object", "name", "args", "code"}),
    "allocate_port": frozenset({"capture", "reserve_before_start"}),
    "new_connection": frozenset({"capture", "port"}),
    "send": frozenset({"text", "connection"}),
    "send_bytes": frozenset({"hex", "connection", "repeat"}),
    "read_connection": frozenset({"connection"}),
    "assert_log": frozenset({"contains", "not_contains", "contains_any", "timeout_ms"}),
    "assert_file": frozenset(
        {"path", "exists", "contains", "equals_file", "suspended_task", "timeout_ms"}
    ),
    "write_file": frozenset({"path", "content"}),
    "rename_file": frozenset({"path", "to"}),
    "chmod": frozenset({"path", "mode"}),
    "write_stdin": frozenset({"text"}),
    "restart_server": frozenset(
        {"wait_ms", "down_ms", "checkpoint_timeout_ms", "reset_db", "ignore_sighup", "arguments"}
    ),
    "wait_for_server_exit": frozenset({"timeout_ms", "exit_code", "termination"}),
}
SUSPENDED_TASK_ASSERTION_FIELDS = frozenset(
    {"waif_class", "waif_owner", "anonymous_object", "anonymous_owner"}
)


def _require_mapping(data: object, context: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError(f"{context} must be a mapping")
    return data


def _reject_unknown_fields(data: dict[str, Any], allowed: frozenset[str], context: str) -> None:
    unknown = sorted((key for key in data if key not in allowed), key=repr)
    if not unknown:
        return
    noun = "field" if len(unknown) == 1 else "fields"
    names = ", ".join(str(key) for key in unknown)
    raise ValueError(f"Unknown {noun} in {context}: {names}")


_REQUIREMENT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_]*$")
# A builtin requirement may add /N: the builtin must accept being called with N arguments.
_BUILTIN_REQUIREMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_]*(/[0-9]+)?$")


def _require_name_list(value: Any, field_name: str, *, allow_scalar: bool = False) -> list[str]:
    if allow_scalar and isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ValueError(f"requires.{field_name} must be a list of names")
    pattern = _BUILTIN_REQUIREMENT_RE if field_name == "builtins" else _REQUIREMENT_NAME_RE
    if any(not isinstance(item, str) or pattern.fullmatch(item) is None for item in value):
        raise ValueError(f"requires.{field_name} must contain only non-empty names")
    return list(value)


@dataclass
class SetupTeardown:
    """Setup or teardown block for test suite or individual test."""

    permission: str = "programmer"
    code: str | list[str] = ""

    @property
    def text(self) -> str:
        """The code as one string."""
        return self.code if isinstance(self.code, str) else "\n".join(self.code)

    @property
    def code_lines(self) -> list[str]:
        """The code as a list: the non-blank lines of a string, or the list as written."""
        if isinstance(self.code, str):
            return [line for line in self.code.strip().split("\n") if line.strip()]
        return self.code


@dataclass
class OutputExpect:
    """Expected output from raw commands.

    For testing notify() output from command execution.
    Exactly ONE of these should be set.
    """

    exact: str | list[str] | None = None  # Exact line(s) match
    match: str | None = None  # Regex match on joined output
    contains: str | None = None  # Substring in joined output


@dataclass
class Expectation:
    """Expected test outcome.

    Every configured assertion is enforced. Compatible assertions may be
    combined.

    - value: Exact value match
    - error: MOO error code (E_TYPE, E_DIV, etc.)
    - type: Type check (int, float, str, list, map, obj, err)
    - match: Regex match on string result
    - contains: List/map contains value
    - range: Numeric range [min, max] (inclusive)
    - satisfies: MOO code predicate
    - notifications: Expected notification messages
    - output: Expected notify() output from raw commands
    """

    value: MooValue = None
    error: str | None = None
    type: str | None = None
    match: str | None = None
    contains: MooValue = None
    range: list[float] | None = None
    satisfies: str | None = None
    notifications: list[str] | None = None
    output: OutputExpect | None = None


@dataclass
class VerbSetup:
    """Declarative verb creation for test setup."""

    object: str  # Object ref (supports {var})
    name: str  # Verb name
    args: list[str]  # Verb args like ["this", "none", "this"]
    code: str  # Verb body


@dataclass
class NewConnection:
    """Open a new socket connection (for lifecycle testing)."""

    capture: str  # Variable name to store connection handle
    port: int | str | None = None  # Optional target port, literal or captured variable


@dataclass
class AllocatePort:
    """Capture an available localhost TCP port for tests that create listeners."""

    capture: str  # Variable name to store the allocated port number
    reserve_before_start: bool = False


@dataclass
class SendOnConnection:
    """Send raw text on a specific connection."""

    text: str  # Raw text to send
    connection: str  # Connection variable name


@dataclass
class SendBytesOnConnection:
    """Send raw bytes, represented as hex, on a specific connection."""

    hex: str  # Hex-encoded bytes to send
    connection: str  # Connection variable name
    repeat: int = 1  # Send the decoded bytes this many times, as one write


@dataclass
class ReadConnection:
    """Read pending output from a specific connection without sending input."""

    connection: str  # Connection variable name


@dataclass
class LogAssertion:
    """Assert that the server log contains expected text.

    Used with the assert_log step type to verify server_log() output.
    Only checks log entries written since the current test started.
    """

    contains: str | None = None  # Text that must be present in recent log entries
    not_contains: str | None = None  # Text that must be absent from recent log entries
    contains_any: list[str] | None = None  # At least one diagnostic must be present
    timeout_ms: int = 0  # Wait up to this long for present text to be written


@dataclass
class SuspendedTaskAssertion:
    """Expected object roots in one suspended activation's ``state`` local."""

    waif_class: int
    waif_owner: int
    anonymous_object: int
    anonymous_owner: int


@dataclass
class FileAssertion:
    """Assert that a file on disk has expected state.

    Used with the assert_file step type to verify file existence and contents.
    The path is relative to the server's working directory (server_dir).
    """

    path: str  # Path relative to server_dir
    exists: bool = True  # Whether the file should exist
    contains: str | None = None  # Optional substring to find in file contents
    equals_file: str | None = None  # Optional byte-exact reference under server_db_dir
    suspended_task: SuspendedTaskAssertion | None = None
    timeout_ms: int = 0  # Optional deadline for output creation


@dataclass
class WriteFile:
    """Write a file to disk on the test host.

    Used with the write_file step type to create test fixtures before
    running MOO code that reads from files. The path is relative to
    the server's working directory (server_dir).
    """

    path: str  # Path relative to server_dir
    content: str  # File contents to write


@dataclass
class WriteStdin:
    """Write text to the managed server process stdin."""

    text: str


@dataclass
class RestartServer:
    """Restart the managed server process and reconnect transport."""

    wait_ms: int = 0  # Optional pause after restart before next step
    down_ms: int = 0  # Optional pause while the process is fully stopped, before restart
    checkpoint_timeout_ms: int | None = None  # Require fresh published checkpoint before stop
    reset_db: bool = False  # Reload the original fixture instead of adopting a checkpoint
    ignore_sighup: bool = False  # Start with inherited POSIX SIGHUP ignore
    arguments: list[str] | None = None  # Literal argv tokens for this launch only


@dataclass
class RenameFile:
    """Rename an existing regular file within server_dir without overwriting."""

    path: str
    to: str


@dataclass
class Chmod:
    """Set ordinary POSIX permissions within server_dir, including the directory itself."""

    path: str
    mode: int


@dataclass
class WaitForServerExit:
    """Require an exact clean code or narrowly normalized natural termination."""

    timeout_ms: int
    exit_code: int | None = None
    termination: str | None = None


@dataclass
class TestStep:
    """A single step in a multi-step test.

    Steps execute sequentially, with optional variable capture.
    Variables can be substituted in subsequent steps using {varname} syntax.

    Exactly ONE of these should be set:
    - run: MOO code to execute (wrapped in ; prefix)
    - command: Raw command to send (for testing command parser)
    - verb_setup: Declarative verb creation
    - allocate_port: Capture an available localhost TCP port
    - new_connection: Open a new socket connection
    - send: Send raw text on a specific connection
    - send_bytes: Send raw hex bytes on a specific connection
    - read_connection: Read pending output from a specific connection
    - close_connection: Close a connection
    - wait: Pause for N milliseconds (no socket communication)
    - assert_log: Verify server log contains expected text
    - assert_file: Verify file existence and contents on disk
    - write_file: Create a file on the test host
    - write_stdin: Write text to the managed server process stdin
    - restart_server: Restart managed server process in-place
    - wait_for_server_exit: Observe an exact code or portable natural termination
    """

    run: str | None = None  # MOO code to execute
    command: str | None = None  # Raw command (no ; prefix)
    verb_setup: VerbSetup | None = None  # Declarative verb creation
    allocate_port: AllocatePort | None = None  # Capture an available localhost TCP port
    new_connection: NewConnection | None = None  # Open new connection
    send: SendOnConnection | None = None  # Send on specific connection
    send_bytes: SendBytesOnConnection | None = None  # Send raw bytes on connection
    read_connection: ReadConnection | None = None  # Read pending output on connection
    close_connection: str | None = None  # Close a connection by name
    wait: int | None = None  # Pause for N milliseconds
    assert_log: LogAssertion | None = None  # Verify server log content
    assert_file: FileAssertion | None = None  # Verify file on disk
    write_file: WriteFile | None = None  # Create file on test host
    write_stdin: WriteStdin | None = None  # Write to managed server process stdin
    restart_server: RestartServer | None = None  # Restart managed server
    wait_for_server_exit: WaitForServerExit | None = None  # Observe natural managed exit
    signal_server: str | None = None  # Named POSIX signal to managed PID
    rename_file: RenameFile | None = None  # Rotate logs or promote panic output
    chmod: Chmod | None = None  # Set confined host permissions
    capture: str | None = None  # Variable name to store result
    as_: str | None = None  # Permission for this step (wizard, programmer)
    expect: Expectation | None = None  # Optional assertion on this step's result
    poll_ms: int | None = None  # Rerun `run` until `expect` holds, up to N ms

    @property
    def action(self) -> str:
        """The name of the action field that is set."""
        return next((name for name in STEP_ACTIONS if getattr(self, name) is not None), "unknown")


@dataclass
class MooTestCase:
    """A single test case."""

    name: str
    description: str = ""
    skip: bool | str = False
    skip_if: str | None = None
    permission: str = "programmer"
    setup: SetupTeardown | None = None
    teardown: SetupTeardown | None = None
    # Builtins and features this test needs beyond its suite's requires.
    requires: "Requirements" = field(default_factory=lambda: Requirements())

    # Code to execute - ONE of these should be set:
    code: str | None = None  # Expression (wrapped in "return <code>;")
    statement: str | None = None  # Statement(s) - forced into database statement mode
    verb: str | None = None  # Verb spec like "#0:do_login_command"
    steps: list["TestStep"] = field(default_factory=list)  # Multi-step test

    # Arguments (for verb calls)
    args: list[MooValue] = field(default_factory=list)
    argstr: str = ""

    # Expected outcome
    expect: Expectation = field(default_factory=Expectation)

    # Cleanup steps (always run, even on failure)
    cleanup: list["TestStep"] = field(default_factory=list)

    # How long each command of this test waits for its reply; None keeps the
    # transport's default.
    timeout_ms: int | None = None

    # Capability dependencies
    provides: str | None = None  # Capability this test provides (e.g., "fork", "queued_tasks")
    assumes: list[str] = field(default_factory=list)  # Capabilities this test assumes

    def has_steps(self) -> bool:
        """Check if this is a multi-step test."""
        return len(self.steps) > 0

    def get_code_to_execute(self) -> str:
        """Get the MOO code to execute for this test.

        Returns the code wrapped appropriately:
        - code: wrapped in "return <code>;"
        - statement: prefixed with an explicit statement-mode marker
        - verb: generates verb call code
        - steps: raises ValueError (steps are handled separately by runner)
        """
        if self.steps:
            raise ValueError(
                f"Test '{self.name}' uses steps - call runner._execute_steps() instead"
            )
        if self.code:
            code = self.code.strip()
            # Don't double-wrap if already has return
            if code.startswith("return "):
                return code if code.endswith(";") else code + ";"
            return f"return {code};"
        elif self.statement:
            stmt = self.statement.strip()
            stmt = stmt if stmt.endswith(";") else stmt + ";"
            return force_statement_mode(stmt)
        elif self.verb:
            # Parse verb spec like "#0:do_login_command"
            args_str = ", ".join(value_to_moo(a) for a in self.args)
            return f"return {self.verb}({args_str});"
        else:
            raise ValueError(f"Test '{self.name}' has no code, statement, verb, or steps")


def force_statement_mode(code: str) -> str:
    """Prefix a MOO program so database eval verbs cannot treat it as an expression."""
    stripped = code.strip()
    return stripped if stripped.startswith(";") else f"; {stripped}"


@dataclass
class Requirements:
    """Test suite requirements."""

    builtins: list[str] = field(default_factory=list)
    features: list[str] = field(default_factory=list)
    min_version: str | None = None
    config: list[str] = field(default_factory=list)


@dataclass
class MooTestSuite:
    """A collection of test cases."""

    name: str
    description: str = ""
    version: str = "1.0"
    skip: bool | str = False
    server_db: str | None = None
    requires: Requirements = field(default_factory=Requirements)
    setup: SetupTeardown | None = None
    teardown: SetupTeardown | None = None
    tests: list[MooTestCase] = field(default_factory=list)

    # Capability dependencies (suite-level defaults for all tests)
    provides: str | None = None  # Capability this suite provides
    assumes: list[str] = field(default_factory=list)  # Capabilities this suite assumes


def validate_test_suite(data: object) -> MooTestSuite:
    """Validate and convert one loaded YAML document to a test suite.

    Raises:
        ValueError: If a field is missing, unknown, or has the wrong type
    """
    suite = _Fields(data, SUITE_FIELDS, "test suite")
    for required in ("name", "tests"):
        if required not in suite:
            raise ValueError(f"Test suite must have a '{required}' field")
    if not isinstance(suite["tests"], list):
        raise ValueError("Test suite 'tests' field must be a list")

    requires = _parse_suite_requirements(suite.get("requires", {}))
    setup = _parse_setup_teardown(suite["setup"], "suite setup") if "setup" in suite else None
    teardown = (
        _parse_setup_teardown(suite["teardown"], "suite teardown") if "teardown" in suite else None
    )
    tests = [
        _parse_test_case(expanded, f"test #{number}")
        for number, test_data in enumerate(suite["tests"], start=1)
        for expanded in _expand_table_test(test_data, f"test #{number}")
    ]
    _validate_terminal_server_exits(tests, teardown)

    return MooTestSuite(
        name=suite.string("name"),
        description=suite.string("description", ""),
        version=suite.string("version", "1.0"),
        skip=suite.skip(),
        server_db=suite.optional_string("server_db"),
        requires=requires,
        setup=setup,
        teardown=teardown,
        tests=tests,
        provides=suite.optional_string("provides"),
        assumes=suite.string_or_list("assumes"),
    )


class _Fields:
    """Typed access to one YAML mapping that may hold only the allowed fields."""

    def __init__(self, data: object, allowed: frozenset[str], context: str) -> None:
        self._data = _require_mapping(data, context)
        self._context = context
        _reject_unknown_fields(self._data, allowed, context)

    def __contains__(self, name: str) -> bool:
        return name in self._data

    def __getitem__(self, name: str) -> Any:
        if name not in self._data:
            raise ValueError(f"{self._context} must specify {name}")
        return self._data[name]

    def get(self, name: str, default: Any = None) -> Any:
        return self._data.get(name, default)

    def error(self, name: str, expected: str) -> ValueError:
        return ValueError(f"{self._context} {name} must be {expected}")

    def string(self, name: str, default: str | None = None) -> str:
        """A string field, required unless it has a default."""
        value = self[name] if default is None else self.get(name, default)
        if not isinstance(value, str):
            raise self.error(name, "a string")
        return value

    def optional_string(self, name: str) -> str | None:
        return None if self.get(name) is None else self.string(name)

    def code(self, name: str) -> str:
        """Required MOO code. A table can fill in a whole field with a bare number."""
        value = self[name]
        return str(value) if type(value) in (int, float) else self.string(name)

    def optional_code(self, name: str) -> str | None:
        return None if self.get(name) is None else self.code(name)

    def boolean(self, name: str, default: bool) -> bool:
        value = self.get(name, default)
        if not isinstance(value, bool):
            raise self.error(name, "a boolean")
        return value

    def integer(self, name: str, default: int | None = None, *, minimum: int | None = None) -> int:
        """An integer field, required unless it has a default. A boolean is not one."""
        value = self[name] if default is None else self.get(name, default)
        if type(value) is not int or (minimum is not None and value < minimum):
            kinds = {None: "an integer", 0: "a non-negative integer", 1: "a positive integer"}
            raise self.error(name, kinds[minimum])
        return value

    def optional_integer(self, name: str, *, minimum: int | None = None) -> int | None:
        return self.integer(name, minimum=minimum) if name in self else None

    def string_list(self, name: str) -> list[str]:
        value = self[name]
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise self.error(name, "a list of strings")
        return list(value)

    def string_or_list(self, name: str) -> list[str]:
        """A list of strings; one string is a list of one and a missing field is empty."""
        if name not in self:
            return []
        value = self[name]
        return [value] if isinstance(value, str) else self.string_list(name)

    def skip(self) -> bool | str:
        value = self.get("skip", False)
        if not isinstance(value, (bool, str)):
            raise self.error("skip", "a boolean or a reason")
        return value


def _moo_value(value: object, context: str) -> MooValue:
    """Require a YAML value that a MOO literal can represent."""
    if value is None or isinstance(value, (str, int, float)):
        return value
    if isinstance(value, list):
        return [_moo_value(item, context) for item in value]
    if isinstance(value, dict):
        pairs: dict[MooKey, MooValue] = {}
        for key, item in value.items():
            if not isinstance(key, (str, int, float)):
                raise ValueError(f"{context} has a map key MOO cannot represent: {key!r}")
            pairs[key] = _moo_value(item, context)
        return pairs
    raise ValueError(f"{context} has a value MOO cannot represent: {value!r}")


def _parse_suite_requirements(data: object) -> Requirements:
    requires = _Fields(data, REQUIREMENTS_FIELDS, "test suite requirements")
    config = _require_name_list(requires.get("config", []), "config", allow_scalar=True)
    unknown_config = sorted(set(config) - SUPPORTED_CONFIG_REQUIREMENTS)
    if unknown_config:
        raise ValueError("requires.config contains unsupported names: " + ", ".join(unknown_config))
    min_version = requires.get("min_version")
    if min_version is not None:
        parse_min_version(min_version)
    parsed = _parse_names(requires, "suite requires.features")
    parsed.min_version = min_version
    parsed.config = config
    return parsed


def _parse_names(requires: _Fields, features_context: str) -> Requirements:
    """The builtins and features that suites and tests may both require."""
    features = _require_name_list(requires.get("features", []), "features")
    check_feature_names(features, features_context)
    return Requirements(
        builtins=_require_name_list(requires.get("builtins", []), "builtins"),
        features=features,
    )


def _validate_terminal_server_exits(
    tests: list[MooTestCase], suite_teardown: SetupTeardown | None
) -> None:
    """Fail closed when a natural server exit is followed by live-server work."""
    terminal_tests: list[MooTestCase] = []
    for test_number, test in enumerate(tests, start=1):
        exited = False
        for step_number, step in enumerate(test.steps, start=1):
            if step.wait_for_server_exit is not None:
                if exited:
                    raise ValueError("wait_for_server_exit requires restart after prior exit")
                exited = True
            elif step.restart_server is not None:
                exited = False
            elif exited and step.action not in ACTIONS_WITHOUT_SERVER:
                raise ValueError(
                    f"test #{test_number} may use only assert_log or assert_file after "
                    f"wait_for_server_exit before restart_server (step #{step_number})"
                )
        if not exited:
            continue
        for field_name, declared in (("cleanup", test.cleanup), ("teardown", test.teardown)):
            if declared:
                raise ValueError(
                    f"test #{test_number} cannot declare {field_name} after wait_for_server_exit"
                )
        terminal_tests.append(test)

    if not terminal_tests:
        return
    if len(terminal_tests) != 1 or terminal_tests[0] is not tests[-1]:
        raise ValueError("wait_for_server_exit must occur in the suite's final test")
    if suite_teardown is not None:
        raise ValueError("suite teardown cannot run after wait_for_server_exit")


def _parse_setup_teardown(data: object, context: str) -> SetupTeardown:
    """Parse a setup or teardown block, or a plain string of code."""
    if isinstance(data, str):
        return SetupTeardown(code=data)
    block = _Fields(data, SETUP_TEARDOWN_FIELDS, context)
    code = block.get("code", "")
    return SetupTeardown(
        permission=block.string("permission", "programmer"),
        code=code if isinstance(code, str) else block.string_list("code"),
    )


def _parse_output_expect(data: object, context: str) -> OutputExpect:
    """Parse expected command output; a bare string or list is an exact match."""
    if isinstance(data, (str, list)):
        data = {"exact": data}
    output = _Fields(data, OUTPUT_EXPECT_FIELDS, context)
    exact = output.get("exact")
    return OutputExpect(
        exact=output.string_list("exact")
        if isinstance(exact, list)
        else output.optional_string("exact"),
        match=output.optional_string("match"),
        contains=output.optional_string("contains"),
    )


def _parse_expectation(data: object, context: str, *, action: str | None = None) -> Expectation:
    """Parse an expectation on a whole test, or on one step's ``action``."""
    expect = _Fields(data, EXPECTATION_FIELDS, context)
    subject = context if action is None else f"{context}: {action}"
    if action in OUTPUT_ACTIONS:
        if any(name in expect for name in EXPECTATION_FIELDS - {"output"}):
            raise ValueError(f"{subject} only supports output expectations")
    elif action is not None and action not in RESULT_ACTIONS:
        raise ValueError(f"{subject} does not produce an expectation result")
    elif "output" in expect:
        raise ValueError(f"{subject} does not support output expectations")

    satisfies = expect.optional_string("satisfies")
    if satisfies is not None and "__actual__" not in satisfies:
        raise ValueError(f"{context} satisfies must reference __actual__")

    bounds = expect.get("range")
    if bounds is not None and not (
        isinstance(bounds, list)
        and len(bounds) == 2
        and all(type(bound) in (int, float) for bound in bounds)
    ):
        raise expect.error("range", "a list of two numbers")

    return Expectation(
        value=_moo_value(expect.get("value"), f"{context} value"),
        error=expect.optional_string("error"),
        type=expect.optional_string("type"),
        match=expect.optional_string("match"),
        contains=_moo_value(expect.get("contains"), f"{context} contains"),
        range=bounds,
        satisfies=satisfies,
        notifications=(
            None if expect.get("notifications") is None else expect.string_list("notifications")
        ),
        output=(
            _parse_output_expect(expect["output"], f"{context} output")
            if "output" in expect
            else None
        ),
    )


def _expand_table_test(data: object, context: str) -> list[dict[str, Any]]:
    """Expand a table-driven test template into concrete test dictionaries."""
    data = _require_mapping(data, context)
    _reject_unknown_fields(data, TEST_FIELDS, context)
    table = data.get("table")
    if table is None:
        return [data]
    table = _require_mapping(table, f"{context} table")
    _reject_unknown_fields(table, TABLE_FIELDS, f"{context} table")

    rows, columns = _table_rows(table, context)
    expanded: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        variables = _table_row_variables(row, columns, index)
        variables.setdefault("index", index)
        row_requires = variables.pop(_ROW_REQUIRES, {})
        template = deepcopy({key: value for key, value in data.items() if key != "table"})
        case = _substitute_table_values(template, variables)
        if row_requires:
            requires = dict(_require_mapping(case.get("requires", {}), f"{context} requirements"))
            _merge_row_requires(requires, row_requires)
            case["requires"] = requires
        expanded.append(case)
    return expanded


# A table row may end with {requires: {features: [...], builtins: [...]}} (list
# rows) or carry a requires key (mapping rows): needs of only the cases built
# from that row.
_ROW_REQUIRES = "__row_requires__"


def _row_requirement(value: Any) -> dict[str, list[str]]:
    value = _require_mapping(value, "table row requires")
    _reject_unknown_fields(value, TEST_REQUIREMENTS_FIELDS, "table row requires")
    return {
        field_name: _require_name_list(value[field_name], field_name)
        for field_name in ("features", "builtins")
        if field_name in value
    }


def _merge_row_requires(target: dict[str, list[str]], extra: dict[str, list[str]]) -> None:
    for field_name, names in extra.items():
        target[field_name] = list(dict.fromkeys([*target.get(field_name, []), *names]))


def _table_rows(table: dict[str, Any], context: str) -> tuple[list[Any], Any]:
    has_rows = "rows" in table
    has_product = "product" in table
    if has_rows == has_product:
        raise ValueError("Test table must include exactly one of rows or product")

    if has_rows:
        rows = table.get("rows")
        if not isinstance(rows, list):
            raise ValueError("Test table rows must be a list")
        return rows, table.get("columns")

    return _table_product_rows(table.get("product"), context), None


def _table_product_rows(table_product: Any, context: str) -> list[dict[str, Any]]:
    if not isinstance(table_product, list) or not table_product:
        raise ValueError("Test table product must be a non-empty list")

    axes: list[list[dict[str, Any]]] = []
    for axis_index, axis in enumerate(table_product):
        axis_context = f"{context} table product axis #{axis_index + 1}"
        axis = _require_mapping(axis, axis_context)
        _reject_unknown_fields(axis, TABLE_PRODUCT_AXIS_FIELDS, axis_context)
        rows = axis.get("rows")
        if not isinstance(rows, list) or not rows:
            raise ValueError("Test table product axes must include a non-empty rows list")
        columns = axis.get("columns")
        axes.append(
            [
                _table_row_variables(row, columns, index, include_index=False)
                for index, row in enumerate(rows)
            ]
        )

    expanded: list[dict[str, Any]] = []
    for combination in product(*axes):
        variables: dict[str, Any] = {}
        row_requires: dict[str, list[str]] = {}
        for axis_variables in combination:
            axis_variables = dict(axis_variables)
            _merge_row_requires(row_requires, axis_variables.pop(_ROW_REQUIRES, {}))
            overlap = set(variables).intersection(axis_variables)
            if overlap:
                names = ", ".join(sorted(overlap))
                raise ValueError(f"Product table variables must be unique: {names}")
            variables.update(axis_variables)
        if row_requires:
            variables[_ROW_REQUIRES] = row_requires
        expanded.append(variables)
    return expanded


def _table_row_variables(
    row: Any,
    columns: Any,
    index: int,
    *,
    include_index: bool = True,
) -> dict[str, Any]:
    row_requires: dict[str, list[str]] = {}
    if isinstance(row, dict):
        variables = dict(row)
        if "requires" in variables:
            row_requires = _row_requirement(variables.pop("requires"))
    else:
        if not isinstance(columns, list) or not all(isinstance(item, str) for item in columns):
            raise ValueError("List table rows require string columns")
        if not isinstance(row, list):
            raise ValueError("Table row must be a mapping or list")
        if (
            len(row) == len(columns) + 1
            and isinstance(row[-1], dict)
            and set(row[-1]) == {"requires"}
        ):
            row_requires = _row_requirement(row[-1]["requires"])
            row = row[:-1]
        if len(row) != len(columns):
            raise ValueError("Table row length must match columns length")
        variables = dict(zip(columns, row))
    if row_requires:
        variables[_ROW_REQUIRES] = row_requires
    if include_index:
        variables.setdefault("index", index)
    return variables


def _substitute_table_values(value: Any, variables: dict[str, Any]) -> Any:
    if isinstance(value, str):
        return _substitute_table_string(value, variables)
    if isinstance(value, list):
        return [_substitute_table_values(item, variables) for item in value]
    if isinstance(value, dict):
        return {key: _substitute_table_values(item, variables) for key, item in value.items()}
    return value


def _substitute_table_string(value: str, variables: dict[str, Any]) -> Any:
    if value.startswith("{") and value.endswith("}") and value.count("{") == 1:
        key = value[1:-1]
        if key in variables:
            return variables[key]

    result = value
    for key, replacement in variables.items():
        result = result.replace("{" + key + "}", str(replacement))
    return result


def _parse_test_step(data: object, context: str) -> TestStep:
    """Parse a single test step from YAML data."""
    fields = _Fields(data, STEP_FIELDS, context)
    actions = [name for name in STEP_ACTIONS if name in fields]
    if not actions:
        raise ValueError(
            "Test step must have an action field "
            f"({', '.join(STEP_ACTIONS[:-1])}, or {STEP_ACTIONS[-1]})"
        )
    if len(actions) > 1:
        raise ValueError("Test step must have exactly one action field")
    action = actions[0]

    step = TestStep(
        capture=fields.optional_string("capture"),
        as_=fields.optional_string("as"),
        poll_ms=fields.optional_integer("poll_ms", minimum=1),
    )
    if "expect" in fields:
        step.expect = _parse_expectation(fields["expect"], f"{context} expectation", action=action)
    if step.poll_ms is not None and (action != "run" or step.expect is None):
        raise ValueError(f"{context} poll_ms requires a run step with an expectation")

    _parse_step_action(step, action, fields, f"{context} {action}")
    return step


def _parse_step_action(step: TestStep, action: str, fields: _Fields, context: str) -> None:
    """Set the one action field of ``step`` from its YAML payload."""
    payload = fields[action]
    if action == "run":
        step.run = fields.code(action)
    elif action == "command":
        step.command = fields.string(action)
    elif action == "close_connection":
        step.close_connection = fields.string(action)
    elif action == "wait":
        step.wait = fields.integer(action, minimum=0)
    elif action == "signal_server":
        if not isinstance(payload, str) or payload not in POSIX_SIGNAL_NAMES:
            raise fields.error(action, "a named POSIX signal")
        step.signal_server = payload
    elif action == "verb_setup":
        step.verb_setup = _parse_verb_setup(payload, context)
    elif action == "allocate_port":
        step.allocate_port = _parse_allocate_port(payload, context)
    elif action == "new_connection":
        step.new_connection = _parse_new_connection(payload, context)
    elif action == "send":
        step.send = _parse_send(payload, context)
    elif action == "send_bytes":
        step.send_bytes = _parse_send_bytes(payload, context)
    elif action == "read_connection":
        step.read_connection = _parse_read_connection(payload, context)
    elif action == "assert_log":
        step.assert_log = _parse_assert_log(payload, context)
    elif action == "assert_file":
        step.assert_file = _parse_assert_file(payload, context)
    elif action == "write_file":
        step.write_file = _parse_write_file(payload, context)
    elif action == "write_stdin":
        step.write_stdin = _parse_write_stdin(payload, context)
    elif action == "restart_server":
        step.restart_server = _parse_restart_server(payload, context)
    elif action == "wait_for_server_exit":
        step.wait_for_server_exit = _parse_wait_for_server_exit(payload, context)
    elif action == "rename_file":
        step.rename_file = _parse_rename_file(payload, context)
    elif action == "chmod":
        step.chmod = _parse_chmod(payload, context)
    else:
        raise ValueError(f"{context} has no parser")


def _payload(data: object, action: str, context: str, *, shorthand: str | None = None) -> _Fields:
    """An action's payload; with ``shorthand``, a bare string is that one field."""
    if shorthand is not None and isinstance(data, str):
        data = {shorthand: data}
    return _Fields(data, ACTION_PAYLOAD_FIELDS[action], context)


def _parse_verb_setup(data: object, context: str) -> VerbSetup:
    fields = _payload(data, "verb_setup", context)
    return VerbSetup(
        object=fields.string("object"),
        name=fields.string("name"),
        args=fields.string_list("args"),
        code=fields.string("code"),
    )


def _parse_allocate_port(data: object, context: str) -> AllocatePort:
    fields = _payload(data, "allocate_port", context, shorthand="capture")
    return AllocatePort(
        capture=fields.string("capture", "port"),
        reserve_before_start=fields.boolean("reserve_before_start", False),
    )


def _parse_new_connection(data: object, context: str) -> NewConnection:
    fields = _payload(data, "new_connection", context, shorthand="capture")
    port = fields.get("port")
    if port is not None and type(port) not in (int, str):
        raise fields.error("port", "a port number or a captured variable")
    return NewConnection(capture=fields.string("capture", "conn"), port=port)


def _parse_send(data: object, context: str) -> SendOnConnection:
    fields = _payload(data, "send", context)
    return SendOnConnection(text=fields.string("text"), connection=fields.string("connection"))


def _parse_send_bytes(data: object, context: str) -> SendBytesOnConnection:
    fields = _payload(data, "send_bytes", context)
    return SendBytesOnConnection(
        hex=fields.string("hex"),
        connection=fields.string("connection"),
        repeat=fields.integer("repeat", 1, minimum=1),
    )


def _parse_read_connection(data: object, context: str) -> ReadConnection:
    fields = _payload(data, "read_connection", context, shorthand="connection")
    return ReadConnection(connection=fields.string("connection"))


def _parse_assert_log(data: object, context: str) -> LogAssertion:
    fields = _payload(data, "assert_log", context)
    contains_any = None
    if "contains_any" in fields:
        contains_any = fields.string_list("contains_any")
        if not contains_any or "" in contains_any:
            raise ValueError("assert_log contains_any must be a nonempty list of nonempty strings")
    assertion = LogAssertion(
        contains=fields.optional_string("contains"),
        not_contains=fields.optional_string("not_contains"),
        contains_any=contains_any,
        timeout_ms=fields.integer("timeout_ms", 0, minimum=0),
    )
    if assertion.contains is None and assertion.not_contains is None and contains_any is None:
        raise ValueError("assert_log must specify contains, not_contains or contains_any")
    if assertion.timeout_ms and assertion.not_contains is not None:
        # A deadline waits for text to appear; absence has nothing to wait for.
        raise ValueError(f"{context} timeout_ms cannot be used with not_contains")
    return assertion


def _parse_assert_file(data: object, context: str) -> FileAssertion:
    fields = _payload(data, "assert_file", context)
    suspended_task = None
    if "suspended_task" in fields:
        roots = _Fields(
            fields["suspended_task"], SUSPENDED_TASK_ASSERTION_FIELDS, f"{context} suspended_task"
        )
        suspended_task = SuspendedTaskAssertion(
            waif_class=roots.integer("waif_class"),
            waif_owner=roots.integer("waif_owner"),
            anonymous_object=roots.integer("anonymous_object"),
            anonymous_owner=roots.integer("anonymous_owner"),
        )
    assertion = FileAssertion(
        path=fields.string("path"),
        exists=fields.boolean("exists", True),
        contains=fields.optional_string("contains"),
        equals_file=fields.optional_string("equals_file"),
        suspended_task=suspended_task,
        timeout_ms=fields.integer("timeout_ms", 0, minimum=0),
    )
    inspected = (assertion.contains, assertion.equals_file, assertion.suspended_task)
    if not assertion.exists and any(value is not None for value in inspected):
        raise ValueError(f"{context} cannot inspect content when exists is false")
    return assertion


def _parse_write_file(data: object, context: str) -> WriteFile:
    fields = _payload(data, "write_file", context)
    return WriteFile(path=fields.string("path"), content=fields.string("content"))


def _parse_write_stdin(data: object, context: str) -> WriteStdin:
    fields = _payload(data, "write_stdin", context, shorthand="text")
    return WriteStdin(text=fields.string("text"))


def _parse_restart_server(data: object, context: str) -> RestartServer:
    fields = _payload({} if data is None else data, "restart_server", context)
    arguments = fields.get("arguments")
    if "arguments" in fields and (
        not isinstance(arguments, list)
        or any(not isinstance(argument, str) or "\x00" in argument for argument in arguments)
    ):
        raise fields.error("arguments", "a list of NUL-free strings")
    restart = RestartServer(
        wait_ms=fields.integer("wait_ms", 0, minimum=0),
        down_ms=fields.integer("down_ms", 0, minimum=0),
        checkpoint_timeout_ms=fields.optional_integer("checkpoint_timeout_ms", minimum=0),
        reset_db=fields.boolean("reset_db", False),
        ignore_sighup=fields.boolean("ignore_sighup", False),
        arguments=arguments,
    )
    if restart.reset_db and restart.checkpoint_timeout_ms is not None:
        raise ValueError("reset_db cannot be combined with checkpoint_timeout_ms")
    return restart


def _parse_wait_for_server_exit(data: object, context: str) -> WaitForServerExit:
    fields = _payload(data, "wait_for_server_exit", context)
    timeout_ms = fields.integer("timeout_ms", minimum=1)
    if ("exit_code" in fields) == ("termination" in fields):
        raise ValueError(f"{context} must specify exactly one of exit_code or termination")
    if "termination" in fields and fields["termination"] != "abort":
        raise fields.error("termination", "'abort'")
    return WaitForServerExit(
        timeout_ms=timeout_ms,
        exit_code=fields.optional_integer("exit_code"),
        termination=fields.optional_string("termination"),
    )


def _parse_rename_file(data: object, context: str) -> RenameFile:
    fields = _payload(data, "rename_file", context)
    if any(not isinstance(fields.get(name), str) or not fields[name] for name in ("path", "to")):
        raise ValueError(f"{context} requires nonempty path and to")
    return RenameFile(path=fields["path"], to=fields["to"])


def _parse_chmod(data: object, context: str) -> Chmod:
    fields = _payload(data, "chmod", context)
    path = fields.get("path")
    mode = fields.get("mode")
    if not isinstance(path, str) or not path:
        raise ValueError(f"{context} requires a nonempty path")
    if not isinstance(mode, str) or re.fullmatch(r"[0-7]{3}", mode) is None:
        raise fields.error("mode", "a quoted three-digit octal string")
    return Chmod(path=path, mode=int(mode, 8))


def _parse_test_case(data: object, context: str) -> MooTestCase:
    """Parse a single test case from YAML data."""
    test = _Fields(data, TEST_FIELDS - {"table"}, context)
    if "name" not in test:
        raise ValueError("Test case must have a 'name' field")
    if "skip_if" in test:
        try:
            conditions = parse_skip_conditions(test["skip_if"])
        except ValueError as exc:
            raise ValueError(f"{context} skip_if: {exc}") from exc
        check_feature_names(
            [c.name for c in conditions if c.target == "feature"], f"{context} skip_if"
        )
    requires = _Fields(
        test.get("requires", {}), TEST_REQUIREMENTS_FIELDS, f"{context} requirements"
    )
    args = test.get("args", [])
    if not isinstance(args, list):
        raise test.error("args", "a list")
    if test.get("steps") and "expect" in test:
        raise ValueError("multi-step test cannot have a top-level expectation")

    return MooTestCase(
        name=test.string("name"),
        description=test.string("description", ""),
        skip=test.skip(),
        skip_if=test.optional_string("skip_if"),
        requires=_parse_names(requires, f"{context} requires.features"),
        permission=test.string("permission", "programmer"),
        setup=(
            _parse_setup_teardown(test["setup"], f"{context} setup") if "setup" in test else None
        ),
        teardown=(
            _parse_setup_teardown(test["teardown"], f"{context} teardown")
            if "teardown" in test
            else None
        ),
        code=test.optional_code("code"),
        statement=test.optional_code("statement"),
        verb=test.optional_string("verb"),
        steps=_parse_steps(test, "steps", f"{context} step"),
        args=[_moo_value(item, f"{context} args") for item in args],
        argstr=test.string("argstr", ""),
        # A missing top-level expectation means only that execution must succeed.
        expect=(
            _parse_expectation(test["expect"], f"{context} expectation")
            if "expect" in test
            else Expectation()
        ),
        cleanup=_parse_steps(test, "cleanup", f"{context} cleanup step"),
        timeout_ms=test.optional_integer("timeout_ms", minimum=1),
        provides=test.optional_string("provides"),
        assumes=test.string_or_list("assumes"),
    )


def _parse_steps(test: _Fields, name: str, context: str) -> list[TestStep]:
    steps = test.get(name, [])
    if not isinstance(steps, list):
        raise test.error(name, "a list of steps")
    if name == "cleanup" and any(isinstance(step, dict) and "expect" in step for step in steps):
        raise ValueError("cleanup steps cannot have expectations")
    return [
        _parse_test_step(step, f"{context} #{number}") for number, step in enumerate(steps, start=1)
    ]
