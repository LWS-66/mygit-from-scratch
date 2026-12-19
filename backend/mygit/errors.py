"""Shared exception types for mygit core and web API."""

from __future__ import annotations


class MyGitError(Exception):
    """Base class for all expected mygit errors."""

    def __init__(self, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class NotAGitRepo(MyGitError):
    """The path is not a Git repository."""


class NotFound(MyGitError):
    """A revision, branch, path or object could not be found."""


class InvalidRequest(MyGitError):
    """The caller supplied an invalid argument."""


class AmbiguousHash(InvalidRequest):
    """A short hash prefix matches more than one object."""


class CorruptObject(MyGitError):
    """An object exists but could not be parsed."""


class UnsupportedRepository(MyGitError):
    """The repository uses a feature mygit v0.1 does not understand."""
