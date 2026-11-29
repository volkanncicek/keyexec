from enum import StrEnum


class ErrorCode(StrEnum):
    ERROR = "error"
    USAGE = "usage"
    INVALID_NAME = "invalid_name"
    EMPTY_VALUE = "empty_value"
    VALUE_TOO_LONG = "value_too_long"
    NOT_A_TTY = "not_a_tty"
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
    exit_code = 1
    code = ErrorCode.ERROR

    def __init__(self, message: str, code: ErrorCode | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code


class UsageError(KeyexecError):
    exit_code = 2
    code = ErrorCode.USAGE


class MissingSecretError(KeyexecError):
    exit_code = 3
    code = ErrorCode.MISSING_SECRET


class StoreError(KeyexecError):
    exit_code = 4
    code = ErrorCode.STORE_ERROR


class ConfigError(KeyexecError):
    exit_code = 5
    code = ErrorCode.CONFIG_ERROR


class CommandNotFoundError(KeyexecError):
    exit_code = 127
    code = ErrorCode.COMMAND_NOT_FOUND
