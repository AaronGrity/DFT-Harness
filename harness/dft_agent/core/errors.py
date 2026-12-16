"""Input checks and safe, static diagnostics shared by all front ends."""

import json


class InputError(ValueError):
    """A static validation message safe to show without any record content."""


def require(condition, message):
    if not condition:
        raise InputError(message)


def error_message(error, action="owner"):
    if isinstance(error, InputError):
        return str(error)
    if isinstance(error, FileExistsError):
        return "destination already exists, choose a new file or directory"
    if isinstance(error, FileNotFoundError):
        return "file or directory unavailable, check the input location"
    if isinstance(error, json.JSONDecodeError):
        return f"invalid JSON at line {error.lineno}, column {error.colno}"
    if isinstance(error, PermissionError):
        return "access denied or disclosure not authorized"
    if isinstance(error, BlockingIOError):
        return "another operation holds the session lock"
    return f"invalid or unavailable {action} record, see {action} --help"
