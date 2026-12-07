from enum import StrEnum
from typing import ClassVar


class ErrorCode(StrEnum):
    USAGE = "usage"
    INVALID_NAME = "invalid_name"
    EMPTY_VALUE = "empty_value"
    VALUE_TOO_LONG = "value_too_long"
    CONTROL_CHARACTER = "control_character"
    NOT_A_TTY = "not_a_tty"
    STDIN_IS_A_TTY = "stdin_is_a_tty"
    MISMATCH = "mismatch"
    ENTRY_EXISTS = "entry_exists"
    CONFIRMATION_REQUIRED = "confirmation_required"
    ABORTED = "aborted"
    NOTHING_TO_MIGRATE = "nothing_to_migrate"
    MISSING_SECRET = "missing_secret"
    STORE_ERROR = "store_error"
    CONFIG_ERROR = "config_error"
    CONFIG_CHANGED = "config_changed"
    KEYEXEC_NOT_FOUND = "keyexec_not_found"
    JOB_OBJECT = "job_object"
    COMMAND_NOT_FOUND = "command_not_found"


class KeyexecError(Exception):
    # Raised only through a direct subclass, which sets all three: `--help` lists the direct subclasses, and `meaning` is the line it prints for `exit_code`, which docs/cli.md repeats and a test keeps equal.
    exit_code: ClassVar[int]
    code: ErrorCode
    meaning: ClassVar[str]

    def __init__(self, message: str, code: ErrorCode | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code


class JobObjectError(KeyexecError):
    exit_code = 1
    code = ErrorCode.JOB_OBJECT
    meaning = "run on Windows: the child could not be bound to keyexec's lifetime (job object), so nothing was launched"


class UsageError(KeyexecError):
    exit_code = 2
    code = ErrorCode.USAGE
    meaning = "usage error, or a needed confirmation, --yes or --force was missing"


class MissingSecretError(KeyexecError):
    exit_code = 3
    code = ErrorCode.MISSING_SECRET
    meaning = "a referenced entry is missing from the credential store (doctor still prints its report)"


class StoreError(KeyexecError):
    exit_code = 4
    code = ErrorCode.STORE_ERROR
    meaning = "the credential store failed (locked, unavailable, or not Windows or macOS)"


class ConfigError(KeyexecError):
    exit_code = 5
    code = ErrorCode.CONFIG_ERROR
    meaning = "the Claude Code config could not be read, parsed or safely written, or changed during migrate"


class CommandNotFoundError(KeyexecError):
    exit_code = 127
    code = ErrorCode.COMMAND_NOT_FOUND
    meaning = "run: command not found"
