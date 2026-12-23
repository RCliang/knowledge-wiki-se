"""Errors the service names.

A refusal carries three things: the message, for the log and for a client that reads no further; a
stable `code`, for a page that says it in the reader's language; and `params`, what the message was
filled with. The message keeps its wording, so old clients and the MCP tools, which read the message
alone, see what they always saw.
"""
from __future__ import annotations


class CodedError(ValueError):
    """A failure with a stable name. A ValueError too, so that the command line and the tools that
    only read the message handle it as they always did."""

    status = 400

    def __init__(self, code: str, message: str = "", **params):
        super().__init__(message or code)
        self.code = code
        self.params = params

    def payload(self):
        return {"detail": str(self), "code": self.code, "params": self.params}

    def with_status(self, status: int):
        """The same refusal, answered with another status."""
        return Refused(status, self.code, str(self), **self.params)


class Refused(CodedError):
    """A request refused, with the status it is answered by."""

    def __init__(self, status: int, code: str, message: str = "", **params):
        super().__init__(code, message, **params)
        self.status = status


def refused(status: int, code: str, message: str = "", **params) -> Refused:
    return Refused(status, code, message, **params)


def coded(exc: BaseException, code: str, **params) -> CodedError:
    """A failure that was not named yet, named: its message stays."""
    return CodedError(code, str(exc), **params)


def naming(exc: BaseException):
    """`(code, params)` of a failure the service names, or `(None, None)` for any other."""
    if isinstance(exc, CodedError):
        return exc.code, exc.params
    return None, None
